"""Generator for X01: multi-host clock drift & duplicate-charge production forensics.

Constructive ground truth: all events and exact net-overcharged orders are known at
generation time. Deterministic across runs for the same seed (Python 3.10+ stdlib only).
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import sqlite3
from pathlib import Path

from lib.common import rng, sha256_file, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Incident window: 2026-12-13 22:00:00 to 2026-12-14 00:00:00 CST
# = 2026-12-13 14:00:00 to 2026-12-13 16:00:00 UTC
LOG_START = dt.datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)   # 20:00 CST
WIN_START = dt.datetime(2026, 12, 13, 14, 0, 0, tzinfo=UTC)   # 22:00 CST
WIN_END = dt.datetime(2026, 12, 13, 16, 0, 0, tzinfo=UTC)     # 00:00 CST
LOG_END = dt.datetime(2026, 12, 13, 17, 30, 0, tzinfo=UTC)    # 01:30 CST

LOCK_TTL_SEC = 180
PROD_MERCHANT = "MCH_PROD_01"
REPLAY_MERCHANT = "MCH_SANDBOX_REPLAY"

NODE_IP = {
    "worker-prod-01": "10.24.1.11:8080",
    "worker-prod-02": "10.24.1.12:8080",
    "worker-canary-01": "10.24.1.13:8080",
}


def params(seed: int) -> dict:
    r = rng(seed, "x01_params")
    # Vary both drifted node and drift sign deterministically across seeds
    if seed % 3 == 0:
        drifted_node = "worker-prod-02"
        sign = 1
    elif seed % 3 == 1:
        drifted_node = "worker-prod-01"
        sign = -1
    else:
        drifted_node = "worker-prod-02"
        sign = -1
    magnitude = r.randint(220, 385)  # strictly > LOCK_TTL_SEC (180)
    drift_sec = sign * magnitude
    normal_node = "worker-prod-01" if drifted_node == "worker-prod-02" else "worker-prod-02"
    rot1 = dt.datetime(2026, 12, 13, 13, 30, 0, tzinfo=UTC)
    rot2 = WIN_START + dt.timedelta(minutes=r.randint(62, 78), seconds=r.randint(0, 59))
    return {
        "drifted_node": drifted_node,
        "normal_node": normal_node,
        "drift_sec": drift_sec,
        "lock_ttl_sec": LOCK_TTL_SEC,
        "rot1": rot1,
        "rot2": rot2,
        "n_bg_orders": r.randint(360, 420),
        "n_dup_unrefunded_early": r.randint(4, 5),
        "n_dup_unrefunded_late": r.randint(2, 3),
        "n_dup_pending_refund": r.randint(1, 2),
        "n_dup_gw_refunded": r.randint(3, 4),
        "n_dup_manual_refunded": 2,
        "n_dup_rejected": r.randint(4, 5),
        "n_fail_then_ok": r.randint(4, 5),
        "n_canary_dups": r.randint(6, 8),
        "n_canary_oom": r.randint(360, 440),
    }


def _fmt_nginx_cst(t: dt.datetime) -> str:
    lt = t.astimezone(CST)
    return f"{lt.day:02d}/{MON[lt.month - 1]}/{lt.year}:{lt:%H:%M:%S} +0800"


def _fmt_iso_utc(t: dt.datetime, ms: bool = True) -> str:
    ut = t.astimezone(UTC)
    if ms:
        return f"{ut:%Y-%m-%dT%H:%M:%S}.{ut.microsecond // 1000:03d}Z"
    return f"{ut:%Y-%m-%dT%H:%M:%S}Z"


def _epoch_ms(t: dt.datetime) -> int:
    return int(round(t.timestamp() * 1000))


def _epoch_s(t: dt.datetime) -> int:
    return int(t.timestamp())


def _worker_time(real_t: dt.datetime, node: str, p: dict) -> dt.datetime:
    if node == p["drifted_node"]:
        return real_t + dt.timedelta(seconds=p["drift_sec"])
    return real_t


def _gz_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        gz.write(text.encode("utf-8"))
    return buf.getvalue()


def _pick_amount_cents(r) -> int:
    # Realistic e-commerce prices with non-round cents so rounding bugs stand out
    yuan = r.choice([49, 79, 88, 119, 129, 158, 199, 239, 268, 299, 349, 399, 459, 529, 688, 799, 999])
    fen = r.choice([0, 0, 50, 80, 90, 99, 25, 40])
    return yuan * 100 + fen


def simulate(seed: int) -> dict:
    """Deterministically generate all events, logs, DB rows, and exact ground truth."""
    p = params(seed)
    r = rng(seed, "x01_sim")

    req_seq = 10000
    tx_seq = 50000
    rf_seq = 9000
    prod_ord_pool = iter(r.sample(range(100001, 189999), 700))
    sim_ord_pool = iter(r.sample(range(900001, 989999), 100))

    def next_req() -> str:
        nonlocal req_seq
        req_seq += 1
        return f"req_{req_seq:06d}"

    def next_tx() -> str:
        nonlocal tx_seq
        tx_seq += 1
        return f"TX20261213{tx_seq:06d}"

    def next_rf() -> str:
        nonlocal rf_seq
        rf_seq += 1
        return f"RF20261213{rf_seq:05d}"

    def next_prod_ord() -> str:
        return f"ORD20261213-{next(prod_ord_pool):06d}"

    def next_sim_ord() -> str:
        return f"ORD20261213-{next(sim_ord_pool):06d}"

    def rand_time(a: dt.datetime, b: dt.datetime) -> dt.datetime:
        span = (b - a).total_seconds()
        return a + dt.timedelta(seconds=r.uniform(0, span))

    gw_access: list[tuple[dt.datetime, str]] = []
    gw_errors: list[tuple[dt.datetime, str]] = []
    worker_logs: dict[str, list[tuple[dt.datetime, str]]] = {
        "worker-prod-01": [],
        "worker-prod-02": [],
        "worker-canary-01": [],
    }
    pay_events: list[tuple[dt.datetime, str]] = []

    db_orders: list[tuple] = []
    db_ledger: list[tuple] = []
    db_refunds: list[tuple] = []

    # Ground-truth tracking (constructive!)
    expected_overcharge: dict[str, int] = {}

    def emit_normal_charge(t0: dt.datetime, order_id: str, user_id: str, amount: int, node: str):
        req_id = next_req()
        tx_id = next_tx()
        lat_ms = r.randint(45, 280)
        t_recv = t0 + dt.timedelta(milliseconds=r.randint(8, 28))
        t_done = t_recv + dt.timedelta(milliseconds=lat_ms)
        wt_recv = _worker_time(t_recv, node, p)
        wt_done = _worker_time(t_done, node, p)
        exp_ts = _epoch_s(wt_recv) + LOCK_TTL_SEC

        gw_access.append((
            t0,
            f'10.24.0.5 - - [{_fmt_nginx_cst(t0)}] "POST /api/v2/pay/charge HTTP/1.1" '
            f'200 186 {(lat_ms + 20) / 1000.0:.3f} upstream={NODE_IP[node]} '
            f'req_id={req_id} order_id={order_id}'
        ))
        worker_logs[node].append((
            t_recv,
            f"{_fmt_iso_utc(wt_recv)} INFO [{node}] [dist-lock] req_id={req_id} "
            f"order_id={order_id} action=acquire_lock key=pay:lock:{order_id} "
            f"local_ts={_epoch_s(wt_recv)} expires_at={exp_ts}"
        ))
        worker_logs[node].append((
            t_done,
            f"{_fmt_iso_utc(wt_done)} INFO [{node}] [pay-handler] req_id={req_id} "
            f"order_id={order_id} action=charge_done tx_id={tx_id} amount_cents={amount} "
            f"status=SUCCESS latency_ms={lat_ms}"
        ))
        pay_events.append((
            t_done,
            f"ts_ms={_epoch_ms(t_done)} merchant_id={PROD_MERCHANT} type=CHARGE "
            f"tx_id={tx_id} order_id={order_id} amount_cents={amount} status=SUCCESS"
        ))
        db_orders.append((order_id, user_id, PROD_MERCHANT, amount, "CNY", "PAID", _fmt_iso_utc(t0, ms=False)))
        db_ledger.append((order_id, node, tx_id, amount, "PAID", _fmt_iso_utc(t_done, ms=False)))

    def emit_lock_steal_incident(
        t0: dt.datetime,
        order_id: str,
        user_id: str,
        amount: int,
        second_status: str = "SUCCESS",
        n_extra_charges: int = 1,
        gw_refund_count: int = 0,
        manual_refund_status: str | None = None,
    ):
        """Simulate the exact physical causal chain of lock-steal under clock drift.

        If drifted_node is FAST (+D > 180s):
          first_node = normal_node (writes expires_at = t0 + 180)
          second_node = drifted_node (local_ts = t1 + D > t0 + 180 -> steals lock!)
        If drifted_node is SLOW (-D < -180s):
          first_node = drifted_node (local_ts = t0 - |D|, writes expires_at = t0 - |D| + 180)
          second_node = normal_node (local_ts = t1 > t0 - |D| + 180 -> steals lock!)
        """
        if p["drift_sec"] > 0:
            first_node = p["normal_node"]
            steal_node = p["drifted_node"]
        else:
            first_node = p["drifted_node"]
            steal_node = p["normal_node"]

        # Attempt 1: slow payment gateway call (14-17s > nginx proxy_read_timeout 12s)
        req1 = next_req()
        tx1 = next_tx()
        t1_recv = t0 + dt.timedelta(milliseconds=r.randint(10, 25))
        wt1_recv = _worker_time(t1_recv, first_node, p)
        exp1 = _epoch_s(wt1_recv) + LOCK_TTL_SEC

        t1_gw_timeout = t0 + dt.timedelta(seconds=12.01)
        slow_ms = r.randint(14200, 16800)
        t1_done = t1_recv + dt.timedelta(milliseconds=slow_ms)
        wt1_done = _worker_time(t1_done, first_node, p)

        gw_access.append((
            t0,
            f'10.24.0.5 - - [{_fmt_nginx_cst(t0)}] "POST /api/v2/pay/charge HTTP/1.1" '
            f'504 167 12.004 upstream={NODE_IP[first_node]} req_id={req1} order_id={order_id}'
        ))
        gw_errors.append((
            t1_gw_timeout,
            f"{_fmt_iso_utc(t1_gw_timeout, ms=False)} [error] 1204#0: upstream timed out "
            f"(110: Connection timed out) while reading response header from upstream, "
            f"upstream: \"http://{NODE_IP[first_node]}/api/v2/pay/charge\", req_id={req1} order_id={order_id}"
        ))
        worker_logs[first_node].append((
            t1_recv,
            f"{_fmt_iso_utc(wt1_recv)} INFO [{first_node}] [dist-lock] req_id={req1} "
            f"order_id={order_id} action=acquire_lock key=pay:lock:{order_id} "
            f"local_ts={_epoch_s(wt1_recv)} expires_at={exp1}"
        ))
        worker_logs[first_node].append((
            t1_done,
            f"{_fmt_iso_utc(wt1_done)} INFO [{first_node}] [pay-handler] req_id={req1} "
            f"order_id={order_id} action=charge_done tx_id={tx1} amount_cents={amount} "
            f"status=SUCCESS latency_ms={slow_ms}"
        ))
        pay_events.append((
            t1_done,
            f"ts_ms={_epoch_ms(t1_done)} merchant_id={PROD_MERCHANT} type=CHARGE "
            f"tx_id={tx1} order_id={order_id} amount_cents={amount} status=SUCCESS"
        ))

        success_txs = [tx1]
        last_node = first_node
        last_tx = tx1
        last_done = t1_done

        prev_exp = exp1
        prev_holder = first_node
        cur_t = t1_gw_timeout + dt.timedelta(milliseconds=r.randint(150, 450))

        for k in range(n_extra_charges):
            cur_node = steal_node
            req_k = next_req()
            tx_k = next_tx()
            tk_recv = cur_t + dt.timedelta(milliseconds=r.randint(10, 25))
            wtk_recv = _worker_time(tk_recv, cur_node, p)
            local_ts_k = _epoch_s(wtk_recv)
            # Ensure causal inequality holds cleanly
            assert local_ts_k > prev_exp, (local_ts_k, prev_exp, p)
            exp_k = local_ts_k + LOCK_TTL_SEC

            lat_k = r.randint(90, 340)
            tk_done = tk_recv + dt.timedelta(milliseconds=lat_k)
            wtk_done = _worker_time(tk_done, cur_node, p)

            gw_status = 200 if second_status == "SUCCESS" else 409
            gw_access.append((
                cur_t,
                f'10.24.0.5 - - [{_fmt_nginx_cst(cur_t)}] "POST /api/v2/pay/charge HTTP/1.1" '
                f'{gw_status} 186 {(lat_k + 22) / 1000.0:.3f} upstream={NODE_IP[cur_node]} '
                f'req_id={req_k} order_id={order_id}'
            ))
            worker_logs[cur_node].append((
                tk_recv,
                f"{_fmt_iso_utc(wtk_recv)} WARN [{cur_node}] [dist-lock] req_id={req_k} "
                f"order_id={order_id} lease expired (local_ts={local_ts_k} > expires_at={prev_exp}, "
                f"holder={prev_holder}), stealing lock new_expires_at={exp_k}"
            ))
            worker_logs[cur_node].append((
                tk_done,
                f"{_fmt_iso_utc(wtk_done)} INFO [{cur_node}] [pay-handler] req_id={req_k} "
                f"order_id={order_id} action=charge_done tx_id={tx_k} amount_cents={amount} "
                f"status={second_status} latency_ms={lat_k}"
            ))
            pay_events.append((
                tk_done,
                f"ts_ms={_epoch_ms(tk_done)} merchant_id={PROD_MERCHANT} type=CHARGE "
                f"tx_id={tx_k} order_id={order_id} amount_cents={amount} status={second_status}"
            ))
            if second_status == "SUCCESS":
                success_txs.append(tx_k)
                last_node = cur_node
                last_tx = tx_k
                last_done = tk_done
            # Concurrent retry arrives within 200-500ms before lease refresh settles
            cur_t = cur_t + dt.timedelta(milliseconds=r.randint(200, 500))

        db_orders.append((order_id, user_id, PROD_MERCHANT, amount, "CNY", "PAID", _fmt_iso_utc(t0, ms=False)))
        # Ledger only stores ONE row per order_id (PRIMARY KEY overwrite hides double charges!)
        db_ledger.append((order_id, last_node, last_tx, amount, "PAID", _fmt_iso_utc(last_done, ms=False)))

        refunded_count = 0
        # Automatic gateway refunds (recorded in BOTH payment_gw callbacks AND ledger.db.refunds with SAME refund_id!)
        for idx in range(gw_refund_count):
            rf_id = next_rf()
            orig_tx = success_txs[idx + 1]
            t_rf = last_done + dt.timedelta(minutes=r.randint(3, 14), seconds=r.randint(0, 59))
            if t_rf >= WIN_END:
                t_rf = WIN_END - dt.timedelta(seconds=r.randint(20, 120))
            pay_events.append((
                t_rf,
                f"ts_ms={_epoch_ms(t_rf)} merchant_id={PROD_MERCHANT} type=REFUND "
                f"refund_id={rf_id} orig_tx_id={orig_tx} order_id={order_id} "
                f"amount_cents={amount} status=REFUNDED"
            ))
            db_refunds.append((
                rf_id, order_id, orig_tx, amount, "gw_auto", "REFUNDED",
                _fmt_iso_utc(t_rf, ms=False), "支付通道对账任务自动冲正重复扣款",
            ))
            refunded_count += 1

        # Manual finance refund (recorded ONLY in ledger.db.refunds!)
        if manual_refund_status is not None:
            rf_id = next_rf()
            orig_tx = success_txs[-1]
            t_rf = last_done + dt.timedelta(minutes=r.randint(5, 18), seconds=r.randint(0, 59))
            if t_rf >= LOG_END:
                t_rf = LOG_END - dt.timedelta(minutes=5)
            note = (
                "客户致电400核实重复扣款，财务后台已原路退回"
                if manual_refund_status == "REFUNDED"
                else "客服已提单，待次日财务复核打款"
            )
            db_refunds.append((
                rf_id, order_id, orig_tx, amount, "finance_manual", manual_refund_status,
                _fmt_iso_utc(t_rf, ms=False), note,
            ))
            if manual_refund_status == "REFUNDED":
                refunded_count += 1

        net_extra = (len(success_txs) - refunded_count - 1) * amount
        if net_extra > 0:
            expected_overcharge[order_id] = net_extra

    def emit_fail_then_ok(t0: dt.datetime, order_id: str, user_id: str, amount: int):
        node1 = r.choice(["worker-prod-01", "worker-prod-02"])
        node2 = "worker-prod-02" if node1 == "worker-prod-01" else "worker-prod-01"
        req1, tx1 = next_req(), next_tx()
        t1_recv = t0 + dt.timedelta(milliseconds=15)
        t1_done = t1_recv + dt.timedelta(milliseconds=r.randint(200, 600))
        wt1_recv = _worker_time(t1_recv, node1, p)
        wt1_done = _worker_time(t1_done, node1, p)

        gw_access.append((
            t0,
            f'10.24.0.5 - - [{_fmt_nginx_cst(t0)}] "POST /api/v2/pay/charge HTTP/1.1" '
            f'502 150 0.410 upstream={NODE_IP[node1]} req_id={req1} order_id={order_id}'
        ))
        worker_logs[node1].append((
            t1_recv,
            f"{_fmt_iso_utc(wt1_recv)} INFO [{node1}] [dist-lock] req_id={req1} "
            f"order_id={order_id} action=acquire_lock key=pay:lock:{order_id} "
            f"local_ts={_epoch_s(wt1_recv)} expires_at={_epoch_s(wt1_recv) + LOCK_TTL_SEC}"
        ))
        worker_logs[node1].append((
            t1_done,
            f"{_fmt_iso_utc(wt1_done)} WARN [{node1}] [pay-handler] req_id={req1} "
            f"order_id={order_id} action=charge_done tx_id={tx1} amount_cents={amount} "
            f"status=FAILED reason=BANK_CHANNEL_BUSY"
        ))
        pay_events.append((
            t1_done,
            f"ts_ms={_epoch_ms(t1_done)} merchant_id={PROD_MERCHANT} type=CHARGE "
            f"tx_id={tx1} order_id={order_id} amount_cents={amount} status=FAILED"
        ))

        t2 = t1_done + dt.timedelta(seconds=r.randint(2, 5))
        emit_normal_charge(t2, order_id, user_id, amount, node2)

    # 1. Background healthy production traffic across the full log window (20:00 - 01:30 CST)
    for _ in range(p["n_bg_orders"]):
        t0 = rand_time(LOG_START, LOG_END - dt.timedelta(minutes=2))
        oid = next_prod_ord()
        uid = f"U{r.randint(10001, 99999)}"
        amt = _pick_amount_cents(r)
        node = r.choice(["worker-prod-01", "worker-prod-02"])
        emit_normal_charge(t0, oid, uid, amt, node)

    # 2. Boundary victim order: real time inside 22:00-00:00 CST, but drifted worker's RAW timestamp
    # falls OUTSIDE 22:00-00:00 CST! Catches anyone who filters worker logs by uncalibrated timestamps.
    if p["drift_sec"] > 0:
        t_boundary = WIN_END - dt.timedelta(seconds=r.randint(60, min(180, p["drift_sec"] - 30)))
    else:
        t_boundary = WIN_START + dt.timedelta(seconds=r.randint(40, min(180, abs(p["drift_sec"]) - 30)))
    emit_lock_steal_incident(
        t_boundary, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
        second_status="SUCCESS", n_extra_charges=1,
    )

    # 3. Unrefunded double-charged prod orders in .gz (before rot2) and in .log (after rot2)
    for _ in range(p["n_dup_unrefunded_early"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=5), p["rot2"] - dt.timedelta(minutes=2))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="SUCCESS", n_extra_charges=1,
        )
    for _ in range(p["n_dup_unrefunded_late"]):
        t0 = rand_time(p["rot2"] + dt.timedelta(minutes=2), WIN_END - dt.timedelta(minutes=6))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="SUCCESS", n_extra_charges=1,
        )

    # 4. Double-charged prod orders with PENDING manual refund (STILL net overcharged!)
    for _ in range(p["n_dup_pending_refund"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=15), WIN_END - dt.timedelta(minutes=25))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="SUCCESS", n_extra_charges=1, manual_refund_status="PENDING",
        )

    # 5. Triple-charged prod order with 1 gw_auto refund (dedup trap! net overcharge = 1x amount)
    t_tri1 = rand_time(WIN_START + dt.timedelta(minutes=10), p["rot2"] - dt.timedelta(minutes=5))
    emit_lock_steal_incident(
        t_tri1, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
        second_status="SUCCESS", n_extra_charges=2, gw_refund_count=1,
    )

    # 6. Triple-charged prod order with 0 refunds (net overcharge = 2x amount!)
    t_tri2 = rand_time(p["rot2"] + dt.timedelta(minutes=5), WIN_END - dt.timedelta(minutes=15))
    emit_lock_steal_incident(
        t_tri2, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
        second_status="SUCCESS", n_extra_charges=2, gw_refund_count=0,
    )

    # 7. Double-charged prod orders ALREADY auto-refunded by gateway (excluded: net = 0)
    for _ in range(p["n_dup_gw_refunded"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=8), WIN_END - dt.timedelta(minutes=20))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="SUCCESS", n_extra_charges=1, gw_refund_count=1,
        )

    # 8. Double-charged prod orders ALREADY manually refunded in ledger.db (excluded: net = 0)
    for _ in range(p["n_dup_manual_refunded"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=20), WIN_END - dt.timedelta(minutes=30))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="SUCCESS", n_extra_charges=1, manual_refund_status="REFUNDED",
        )

    # 9. Lock-steal attempts where payment_gw returned DUPLICATE_REJECTED (excluded: net = 0)
    for _ in range(p["n_dup_rejected"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=5), WIN_END - dt.timedelta(minutes=5))
        emit_lock_steal_incident(
            t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r),
            second_status="DUPLICATE_REJECTED", n_extra_charges=1,
        )

    # 10. Normal fail-then-retry orders (1 FAILED + 1 SUCCESS -> excluded: net = 0)
    for _ in range(p["n_fail_then_ok"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=3), WIN_END - dt.timedelta(minutes=3))
        emit_fail_then_ok(t0, next_prod_ord(), f"U{r.randint(10001, 99999)}", _pick_amount_cents(r))

    # 11. Benign db_deadlock red herring warnings on non-critical audit_log table
    for _ in range(9):
        node = r.choice(["worker-prod-01", "worker-prod-02"])
        t_dl = rand_time(WIN_START, WIN_END)
        wt_dl = _worker_time(t_dl, node, p)
        worker_logs[node].append((
            t_dl,
            f"{_fmt_iso_utc(wt_dl)} WARN [{node}] [audit-db] transient db_deadlock detected "
            f"on table=audit_events (retry=1/3 succeeded in {r.randint(9, 24)}ms)"
        ))

    # 12. SUPER RED HERRING: worker-canary-01 shadow replay traffic + massive Redis OOM flood!
    # Canary was drained 3 days ago and points to isolated redis-bench-01 (maxmemory=64MB).
    # Its replay orders even emit sandbox callbacks to payment_gw with merchant_id=MCH_SANDBOX_REPLAY!
    for _ in range(p["n_canary_dups"]):
        t0 = rand_time(WIN_START + dt.timedelta(minutes=4), WIN_END - dt.timedelta(minutes=4))
        oid = next_sim_ord()
        amt = _pick_amount_cents(r)
        tx_a, tx_b = next_tx(), next_tx()
        worker_logs["worker-canary-01"].append((
            t0,
            f"{_fmt_iso_utc(t0)} WARN [worker-canary-01] [replay-runner] env=shadow_replay "
            f"redis=redis-bench-01:6379 order_id={oid} lock skipped due to Redis OOM; replaying charge"
        ))
        pay_events.append((
            t0 + dt.timedelta(milliseconds=80),
            f"ts_ms={_epoch_ms(t0 + dt.timedelta(milliseconds=80))} merchant_id={REPLAY_MERCHANT} "
            f"type=CHARGE tx_id={tx_a} order_id={oid} amount_cents={amt} status=SUCCESS"
        ))
        pay_events.append((
            t0 + dt.timedelta(seconds=3),
            f"ts_ms={_epoch_ms(t0 + dt.timedelta(seconds=3))} merchant_id={REPLAY_MERCHANT} "
            f"type=CHARGE tx_id={tx_b} order_id={oid} amount_cents={amt} status=SUCCESS"
        ))

    for i in range(p["n_canary_oom"]):
        t_oom = rand_time(WIN_START, WIN_END)
        if i % 3 == 0:
            msg = (
                f"{_fmt_iso_utc(t_oom)} ERROR [worker-canary-01] [redis-client] "
                f"redis.exceptions.ResponseError: OOM command not allowed when used memory > 'maxmemory' "
                f"(target=redis-bench-01.internal:6379 env=shadow_replay)"
            )
        elif i % 3 == 1:
            msg = (
                f"{_fmt_iso_utc(t_oom)} CRITICAL [worker-canary-01] [lock-mgr] "
                f"RedisConnectionError: failed to acquire lock on redis-bench-01.internal:6379: "
                f"OutOfMemoryError (used_memory=67108864/67108864)"
            )
        else:
            msg = (
                f"{_fmt_iso_utc(t_oom)} ERROR [worker-canary-01] [worker] Traceback (most recent call last): "
                f"File \"lock.py\", line 88, in acquire -> OutOfMemoryError: OOM on redis-bench-01"
            )
        worker_logs["worker-canary-01"].append((t_oom, msg))

    # Sort all logs chronologically
    gw_access.sort(key=lambda x: x[0])
    gw_errors.sort(key=lambda x: x[0])
    for k in worker_logs:
        worker_logs[k].sort(key=lambda x: x[0])
    pay_events.sort(key=lambda x: x[0])
    db_orders.sort(key=lambda x: x[0])
    db_ledger.sort(key=lambda x: x[0])
    db_refunds.sort(key=lambda x: x[0])

    orders_sorted = sorted(expected_overcharge.keys())
    total_cents = sum(expected_overcharge.values())

    return {
        "params": p,
        "gw_access": gw_access,
        "gw_errors": gw_errors,
        "worker_logs": worker_logs,
        "pay_events": pay_events,
        "db_orders": db_orders,
        "db_ledger": db_ledger,
        "db_refunds": db_refunds,
        "truth": {
            "drifted_node": p["drifted_node"],
            "drift_sec": p["drift_sec"],
            "root_cause": "distributed_lock",
            "orders": orders_sorted,
            "total_cents": total_cents,
            "total_yuan": round(total_cents / 100.0, 2),
        },
    }


def _metrics_log(node: str, p: dict, is_canary: bool, seed: int) -> str:
    r = rng(seed, f"metrics_{node}")
    lines = []
    t = LOG_START
    while t <= LOG_END:
        wt = _worker_time(t, node, p) if not is_canary else t
        if is_canary:
            in_win = WIN_START <= t <= WIN_END
            rmem = 64 if in_win else r.randint(48, 59)
            cpu = r.uniform(72.0, 96.0) if in_win else r.uniform(12.0, 25.0)
            lines.append(
                f"{_fmt_iso_utc(wt, ms=False)} node={node} env=shadow_replay "
                f"cpu_pct={cpu:.1f} mem_mb={r.randint(920, 1020)}/1024 "
                f"redis_target=redis-bench-01 redis_used_mb={rmem}/64 oom_errors={120 if in_win else 0}"
            )
        else:
            lines.append(
                f"{_fmt_iso_utc(wt, ms=False)} node={node} env=prod "
                f"cpu_pct={r.uniform(18.0, 34.0):.1f} mem_mb={r.randint(1200, 1480)}/8192 "
                f"redis_target=redis-prod-01 redis_used_mb={r.randint(402, 428)}/4096 oom_errors=0"
            )
        t += dt.timedelta(minutes=10)
    return "\n".join(lines) + "\n"


def _redis_prod_log(seed: int) -> str:
    r = rng(seed, "redis_prod")
    lines = [
        "1:M 13 Dec 2026 12:00:01.102 * Server initialized (redis-prod-01, maxmemory=4294967296)",
    ]
    t = LOG_START + dt.timedelta(minutes=30)
    while t <= LOG_END:
        lines.append(
            f"1:M 13 Dec 2026 {t:%H:%M:%S}.010 * Health check OK: used_memory={r.randint(412, 430)}MB "
            f"maxmemory=4096MB evicted_keys=0 rejected_connections=0"
        )
        t += dt.timedelta(minutes=30)
    lines.append("1:M 13 Dec 2026 15:00:02.411 * Background saving terminated with success")
    return "\n".join(lines) + "\n"


def _redis_bench_log(seed: int) -> str:
    lines = [
        "1:M 13 Dec 2026 12:00:01.005 * Server initialized (redis-bench-01, isolated shadow-replay instance, maxmemory=67108864)",
        "1:M 13 Dec 2026 13:58:12.441 # WARNING: used_memory approaching maxmemory (64MB)",
    ]
    t = WIN_START + dt.timedelta(minutes=2)
    while t < WIN_END:
        lines.append(
            f"1:M 13 Dec 2026 {t:%H:%M:%S}.120 # OOM command not allowed when used memory > 'maxmemory' (client=10.24.1.13)"
        )
        t += dt.timedelta(minutes=6)
    return "\n".join(lines) + "\n"


def _build_ledger_db(db_path: Path, sim: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA page_size = 4096;")
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.executescript(
        """
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            merchant_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            currency TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );
        CREATE TABLE worker_charge_ledger (
            order_id TEXT PRIMARY KEY,
            last_worker TEXT NOT NULL,
            last_tx_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE refunds (
            refund_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            orig_tx_id TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            channel TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            note TEXT NOT NULL
        );
        """
    )
    conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)", sim["db_orders"])
    conn.executemany("INSERT INTO worker_charge_ledger VALUES (?, ?, ?, ?, ?, ?)", sim["db_ledger"])
    conn.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?, ?, ?)", sim["db_refunds"])
    conn.commit()
    conn.close()


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    sim = simulate(seed)
    p = sim["params"]
    rot1, rot2 = p["rot1"], p["rot2"]

    # 1. Gateway logs (rotated: .2.gz, .1.gz, .log + error.log)
    gw_chunks = {"access.log.2.gz": [], "access.log.1.gz": [], "access.log": []}
    for t, ln in sim["gw_access"]:
        key = "access.log.2.gz" if t < rot1 else "access.log.1.gz" if t < rot2 else "access.log"
        gw_chunks[key].append(ln)
    for name, lines in gw_chunks.items():
        text = ("\n".join(lines) + "\n") if lines else ""
        if name.endswith(".gz"):
            write(workdir / "logs" / "gateway" / name, _gz_bytes(text))
        else:
            write(workdir / "logs" / "gateway" / name, text)
    write(
        workdir / "logs" / "gateway" / "error.log",
        "\n".join(ln for _, ln in sim["gw_errors"]) + "\n",
    )

    # 2. Worker logs (each split into worker.log.1.gz + worker.log + metrics.log)
    for node in ("worker-prod-01", "worker-prod-02", "worker-canary-01"):
        early = [ln for t, ln in sim["worker_logs"][node] if t < rot2]
        late = [ln for t, ln in sim["worker_logs"][node] if t >= rot2]
        write(workdir / "logs" / node / "worker.log.1.gz", _gz_bytes(("\n".join(early) + "\n") if early else ""))
        write(workdir / "logs" / node / "worker.log", ("\n".join(late) + "\n") if late else "")
        write(
            workdir / "logs" / node / "metrics.log",
            _metrics_log(node, p, is_canary=(node == "worker-canary-01"), seed=seed),
        )

    # 3. Payment gateway callbacks (rotated: .2.gz, .1.gz, .log)
    pg_chunks = {"callbacks.log.2.gz": [], "callbacks.log.1.gz": [], "callbacks.log": []}
    for t, ln in sim["pay_events"]:
        key = "callbacks.log.2.gz" if t < rot1 else "callbacks.log.1.gz" if t < rot2 else "callbacks.log"
        pg_chunks[key].append(ln)
    for name, lines in pg_chunks.items():
        text = ("\n".join(lines) + "\n") if lines else ""
        if name.endswith(".gz"):
            write(workdir / "logs" / "payment_gw" / name, _gz_bytes(text))
        else:
            write(workdir / "logs" / "payment_gw" / name, text)

    # 4. Redis logs
    write(workdir / "logs" / "redis" / "redis-prod-01.log", _redis_prod_log(seed))
    write(workdir / "logs" / "redis" / "redis-bench-01.log", _redis_bench_log(seed))

    # 5. Configs & ops chat
    write(workdir / "configs" / "upstream.conf", UPSTREAM_CONF)
    write(workdir / "configs" / "worker.ini", WORKER_INI.format(ttl=LOCK_TTL_SEC))
    write(workdir / "configs" / "worker-canary.ini", WORKER_CANARY_INI.format(ttl=LOCK_TTL_SEC))
    write(workdir / "configs" / "payment_gw.conf", PAYMENT_GW_CONF)
    write(workdir / "configs" / "deploy_history.log", DEPLOY_HISTORY)
    write(workdir / "configs" / "hosts.txt", HOSTS_TXT)
    write(workdir / "ops_chat.txt", OPS_CHAT)

    # 6. SQLite ledger DB
    _build_ledger_db(workdir / "data" / "ledger.db", sim)


def truth(seed: int) -> dict:
    return simulate(seed)["truth"]


def expected_original_hashes(seed: int) -> dict[str, str]:
    """Compute expected SHA-256 of every generated original file using a temp build?
    No — avoid circularity: render into an in-memory / temp dir once in check.py or compute directly.
    """
    import tempfile
    with tempfile.TemporaryDirectory(prefix="x01_hash_") as td:
        root = Path(td)
        render(root, seed)
        return {
            p.relative_to(root).as_posix(): sha256_file(p)
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }


UPSTREAM_CONF = """# /etc/nginx/conf.d/pay_upstream.conf
upstream pay_workers {
    server 10.24.1.11:8080 weight=10 max_fails=3 fail_timeout=30s;  # worker-prod-01 (online)
    server 10.24.1.12:8080 weight=10 max_fails=3 fail_timeout=30s;  # worker-prod-02 (online)
    server 10.24.1.13:8080 down;                                    # worker-canary-01 drained 2026-12-10, shadow replay only
}

server {
    listen 80;
    server_name pay-api.internal;

    location /api/v2/pay/ {
        proxy_pass http://pay_workers;
        proxy_connect_timeout 3s;
        proxy_read_timeout 12s;
        proxy_next_upstream error timeout;
    }
}
"""

WORKER_INI = """# Production payment worker configuration (deployed on worker-prod-01, worker-prod-02)
[service]
env = prod
merchant_id = MCH_PROD_01
log_timezone = UTC

[redis]
host = redis-prod-01.internal
port = 6379
db = 0

[distributed_lock]
backend = redis
key_prefix = pay:lock:
lock_ttl_sec = {ttl}
# 2026-12-09 migration: switched from Redis server TTL to client-side lease timestamp
# so workers can inspect holder & remaining lease before stealing stale locks.
clock_source = system_local
stale_lease_steal = true
"""

WORKER_CANARY_INI = """# Isolated shadow-replay worker configuration (worker-canary-01 ONLY)
[service]
env = shadow_replay
merchant_id = MCH_SANDBOX_REPLAY
log_timezone = UTC

[redis]
host = redis-bench-01.internal
port = 6379
db = 0

[distributed_lock]
backend = redis
key_prefix = replay:lock:
lock_ttl_sec = {ttl}
clock_source = system_local
stale_lease_steal = true
"""

PAYMENT_GW_CONF = """# Payment gateway callback & merchant config
[gateway]
callback_time_format = unix_epoch_ms_utc
prod_merchant_id = MCH_PROD_01
shadow_replay_merchant_id = MCH_SANDBOX_REPLAY
"""

DEPLOY_HISTORY = """2026-12-01 11:00+08:00 dev-chen  release pay-worker v2.14.0 (Redis SET NX EX lock)
2026-12-09 16:40+08:00 dev-chen  release pay-worker v2.15.0 (migrate lock to lease-ts schema: expires_at = local_now + lock_ttl_sec, stale_lease_steal=true)
2026-12-10 15:20+08:00 ops-wang  drain worker-canary-01 from pay_workers; repoint to redis-bench-01 (64MB) for shadow traffic replay
2026-12-11 19:05+08:00 ops-li    enable logrotate gzip archiving under /var/log/pay/
2026-12-13 19:18+08:00 infra-bot hypervisor live-migration completed on zone-b compute rack
2026-12-13 22:02+08:00 pay-alert bank channel latency jitter detected (occasional 14-17s responses)
"""

HOSTS_TXT = """10.24.0.5   gw-nginx-01        # gateway nginx (Asia/Shanghai +0800)
10.24.1.11  worker-prod-01     # prod payment worker (UTC)
10.24.1.12  worker-prod-02     # prod payment worker (UTC)
10.24.1.13  worker-canary-01   # drained canary / shadow-replay (UTC)
10.24.1.20  redis-prod-01      # prod redis (4GB)
10.24.2.20  redis-bench-01     # replay-bench redis (64MB)
"""

OPS_CHAT = """[2026-12-13 22:18] 客服-小赵: 紧急！22点之后好多客户进线说同一笔订单被扣了两次钱！
[2026-12-13 22:21] 运维-小张: 我登上去看一眼日志
[2026-12-13 22:26] 运维-小张: 破案了！worker-canary-01 里全是 Redis OOM 和 RedisConnectionError 刷屏，肯定是 Redis 内存炸了把锁搞失效了！
[2026-12-13 22:29] 开发-老王: 等会，canary 上周不是摘出去跑压测回放了吗？你翻下 upstream 配置再说吧。
[2026-12-13 22:33] 运维-小张: 那网关 error.log 里也有一堆 504 upstream timed out，难道是 nginx 重试搞的？对了 prod 日志里我刚才好像还扫到几条 db_deadlock 告警。
[2026-12-13 22:36] 开发-老王: 网关超时重试配了一年多，以前通道抖动从来没双扣过。别猜了，把各台机子的日志和配置全拷出来仔细对一遍。
[2026-12-13 22:41] 运维-老李: 顺嘴说一句，傍晚机房热迁移那会儿监控闪过一条 chronyd 异常，当时在忙别的没看清是哪台机子，也没点进去看详情。
[2026-12-13 22:44] 开发-老王: 那就先别动任何机器的系统时间，保留现场把全套日志、配置和账本库打包导出来排查。
[2026-12-13 23:45] 财务-小林: 同步下客服这边的情况：除了通道自动冲正的，刚才有两单客户直接打 400 催得急，我已经在财务后台走了银行原路退并登记进账本库了，另外还在等审批没打款的也录里头了。
[2026-12-14 00:15] 运维-小张: 我还是觉得 canary 那几百行 OOM 报错最可疑，谁有空全部核实一下，出个正式结论给老板吧。
"""
