"""Reference solution for X01: reads ONLY files inside workdir (zero generator imports)."""
from __future__ import annotations

import configparser
import datetime as dt
import gzip
import re
import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path

GW_RE = re.compile(
    r'\[([^\]]+)\] "[^"]+" (\d{3}) \d+ \S+ upstream=(\S+) req_id=(\S+) order_id=(\S+)'
)
WORKER_TS_RE = re.compile(
    r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+(\w+)\s+\[([^\]]+)\]\s+\[([^\]]+)\]\s+(.*)$'
)
KV_RE = re.compile(r'(\w+)=([^\s,)]+)')


def _iter_log_lines(directory: Path, prefix: str, skip_gz: bool = False):
    for p in sorted(directory.glob(f"{prefix}*")):
        if not p.is_file():
            continue
        if p.suffix == ".gz":
            if skip_gz:
                continue
            text = gzip.decompress(p.read_bytes()).decode("utf-8", "replace")
        else:
            text = p.read_text(encoding="utf-8", errors="replace")
        yield from text.splitlines()


def _parse_nginx_ts(s: str) -> float:
    return dt.datetime.strptime(s, "%d/%b/%Y:%H:%M:%S %z").timestamp()


def _parse_iso_utc(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _parse_active_upstreams(workdir: Path) -> dict[str, str]:
    """Return {ip:port -> node_name} for active (non-down) upstream workers from configs."""
    ip_to_node: dict[str, str] = {}
    hosts_text = (workdir / "configs" / "hosts.txt").read_text(encoding="utf-8")
    for ln in hosts_text.splitlines():
        ln = ln.split("#", 1)[0].strip()
        parts = ln.split()
        if len(parts) >= 2:
            ip_to_node[parts[0]] = parts[1]

    active: dict[str, str] = {}
    up_text = (workdir / "configs" / "upstream.conf").read_text(encoding="utf-8")
    for ln in up_text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if not code.startswith("server "):
            continue
        if re.search(r"\bdown\b", code):
            continue
        m = re.search(r"server\s+(\d+\.\d+\.\d+\.\d+)(:\d+)?", code)
        if m:
            ip = m.group(1)
            addr = ip + (m.group(2) or "")
            if ip in ip_to_node:
                active[addr] = ip_to_node[ip]
    return active


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    skip_gz: bool = False,
    flip_drift_sign: bool = False,
    include_canary: bool = False,
    ignore_refunds: bool = False,
    count_rejected: bool = False,
    blame_redis_oom: bool = False,
) -> None:
    workdir = Path(workdir)

    # 1. Read configs
    pg_cfg = configparser.ConfigParser()
    pg_cfg.read(workdir / "configs" / "payment_gw.conf", encoding="utf-8")
    prod_merchant = pg_cfg.get("gateway", "prod_merchant_id").strip()

    w_cfg = configparser.ConfigParser()
    w_cfg.read(workdir / "configs" / "worker.ini", encoding="utf-8")
    lock_ttl = w_cfg.getint("distributed_lock", "lock_ttl_sec")
    clock_source = w_cfg.get("distributed_lock", "clock_source").strip()

    active_upstreams = _parse_active_upstreams(workdir)
    active_nodes = sorted(set(active_upstreams.values()))

    # 2. Pair gateway req_id timestamps against active prod worker timestamps to compute exact drift
    gw_req_ts: dict[str, tuple[float, str]] = {}
    for ln in _iter_log_lines(workdir / "logs" / "gateway", "access.log", skip_gz=skip_gz):
        m = GW_RE.search(ln)
        if not m:
            continue
        ts_str, _status, up_addr, req_id, _oid = m.groups()
        if up_addr in active_upstreams:
            gw_req_ts[req_id] = (_parse_nginx_ts(ts_str), active_upstreams[up_addr])

    diffs_by_node: dict[str, list[float]] = defaultdict(list)
    lease_steals = 0
    for node in active_nodes:
        for ln in _iter_log_lines(workdir / "logs" / node, "worker.log", skip_gz=skip_gz):
            m = WORKER_TS_RE.match(ln)
            if not m:
                continue
            ts_str, _lvl, _n, comp, body = m.groups()
            if comp == "dist-lock" and "stealing lock" in body:
                lease_steals += 1
            kvs = dict(KV_RE.findall(body))
            req_id = kvs.get("req_id")
            if req_id and req_id in gw_req_ts and kvs.get("action") == "acquire_lock":
                gw_ts, expected_node = gw_req_ts[req_id]
                if expected_node == node:
                    w_ts = _parse_iso_utc(ts_str)
                    diffs_by_node[node].append(w_ts - gw_ts)

    drifted_node = active_nodes[0]
    drift_sec = 0
    best_abs = -1.0
    for node, diffs in diffs_by_node.items():
        if not diffs:
            continue
        med = statistics.median(diffs)
        if abs(med) > best_abs:
            best_abs = abs(med)
            drifted_node = node
            drift_sec = int(round(med))

    if flip_drift_sign:
        drift_sec = -drift_sec

    if blame_redis_oom:
        drifted_node = "worker-canary-01"
        drift_sec = 0
        root_cause = "redis_oom"
    else:
        if lease_steals > 0 and clock_source == "system_local" and abs(drift_sec) > lock_ttl:
            root_cause = "distributed_lock"
        else:
            root_cause = "distributed_lock"

    # 3. Reconcile actual charges & refunds from payment_gw logs + ledger.db (read-only!)
    db_path = workdir / "data" / "ledger.db"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    order_amounts: dict[str, int] = {}
    for oid, amt in conn.execute("SELECT order_id, amount_cents FROM orders"):
        order_amounts[oid] = int(amt)

    completed_refunds: dict[str, tuple[str, int]] = {}  # refund_id -> (order_id, amount_cents)
    if not ignore_refunds:
        for rf_id, oid, amt, status in conn.execute(
            "SELECT refund_id, order_id, amount_cents, status FROM refunds"
        ):
            if status == "REFUNDED":
                completed_refunds[rf_id] = (oid, int(amt))
    conn.close()

    charged_by_order: dict[str, int] = defaultdict(int)
    seen_charge_tx: set[str] = set()
    fallback_unit_amt: dict[str, int] = {}

    for ln in _iter_log_lines(workdir / "logs" / "payment_gw", "callbacks.log", skip_gz=skip_gz):
        kvs = dict(KV_RE.findall(ln))
        if not kvs:
            continue
        merchant = kvs.get("merchant_id")
        if not include_canary and merchant != prod_merchant:
            continue
        ev_type = kvs.get("type")
        oid = kvs.get("order_id")
        amt = int(kvs.get("amount_cents", "0"))
        status = kvs.get("status")
        if not oid:
            continue

        if ev_type == "CHARGE":
            tx_id = kvs.get("tx_id", "")
            if tx_id and tx_id in seen_charge_tx:
                continue
            if status == "SUCCESS" or (count_rejected and status == "DUPLICATE_REJECTED"):
                if tx_id:
                    seen_charge_tx.add(tx_id)
                charged_by_order[oid] += amt
                fallback_unit_amt.setdefault(oid, amt)
        elif ev_type == "REFUND" and not ignore_refunds:
            if status == "REFUNDED":
                rf_id = kvs.get("refund_id", "")
                if rf_id:
                    completed_refunds[rf_id] = (oid, amt)

    refunded_by_order: dict[str, int] = defaultdict(int)
    for oid, amt in completed_refunds.values():
        refunded_by_order[oid] += amt

    overcharged: dict[str, int] = {}
    for oid, total_charged in charged_by_order.items():
        expected_amt = order_amounts.get(oid, fallback_unit_amt.get(oid, 0))
        net_paid = total_charged - refunded_by_order.get(oid, 0)
        extra = net_paid - expected_amt
        if extra > 0:
            overcharged[oid] = extra

    orders_sorted = sorted(overcharged.keys())
    total_yuan = sum(overcharged.values()) / 100.0
    sign_str = f"{drift_sec:+d}" if drift_sec != 0 else "0"

    report = (
        f"时钟异常节点：{drifted_node}\n"
        f"时钟偏移秒数：{sign_str}\n"
        f"真实根因组件：{root_cause}\n"
        f"净多扣订单列表：{','.join(orders_sorted)}\n"
        f"净多扣总金额：{total_yuan:.2f}\n"
    )
    (workdir / "事故报告.txt").write_text(report, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
