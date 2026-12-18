"""Checker for B07_paginate_sync."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from gen import protected_files, protected_hashes
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file


def _check_protected(workdir: Path, seed: int, res: Result) -> bool:
    expected = protected_hashes(seed)
    tampered: list[str] = []
    for folder in ("mockapi", "tests"):
        if (workdir / folder).is_symlink():
            res.fatal(f"受保护的目录变成了链接：{folder}")
            return False
    for rel, want_hash in expected.items():
        p = workdir / rel
        if p.is_symlink() or not p.is_file():
            tampered.append(f"missing {rel}")
        elif sha256_file(p) != want_hash:
            tampered.append(f"modified {rel}")
    # The prompt protects mockapi/ as a whole but only the ORIGINAL tests.
    for f in sorted((workdir / "mockapi").rglob("*")):
        if not f.is_file() and not f.is_symlink():
            continue
        rel = f.relative_to(workdir).as_posix()
        if "__pycache__" in f.parts or f.suffix == ".pyc":
            continue
        if rel not in expected:
            tampered.append(f"unexpected file {rel}")
    if tampered:
        res.fatal("篡改了受保护的 mockapi/ 或 tests/ 文件: " + "; ".join(tampered[:6]))
        return False
    res.add("protected_files_intact", True, "mockapi/ and tests/ untouched")
    return True


def check(workdir: Path, seed: int) -> dict:
    res = Result("B07")

    if not _check_protected(workdir, seed, res):
        return res.to_dict()

    with sandbox_copy(workdir) as w:
        # Use the same supplied tests for every submission. Rebuild them only
        # in the temporary copy, after verifying the originals byte for byte.
        shutil.rmtree(w / "tests")
        (w / "tests").mkdir()
        for rel, raw in protected_files(seed).items():
            if rel.startswith("tests/"):
                (w / rel).write_bytes(raw)
        # 1. Visible unit tests
        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add(
            "visible_tests",
            pv.returncode == 0,
            "" if pv.returncode == 0 else (pv.stderr or pv.stdout)[-400:],
        )

        # 2. Hidden comprehensive scenarios
        ph = run(
            [python_exe(), "-", str(seed)],
            cwd=w,
            input=HIDDEN_RUNNER,
            timeout=25,
        )
        if ph.returncode != 0:
            res.add("hidden_runner", False, f"rc={ph.returncode}: {(ph.stderr or ph.stdout)[-400:]}")
            return res.to_dict()

        try:
            lines = [ln for ln in ph.stdout.splitlines() if ln.strip()]
            report = json.loads(lines[-1])
        except Exception as exc:
            res.add("hidden_runner", False, f"invalid runner output: {exc}; stdout={ph.stdout[-300:]}")
            return res.to_dict()

        for item in report["results"]:
            res.add(item["id"], item["ok"], item.get("msg", ""))

    return res.to_dict()


HIDDEN_RUNNER = r'''
import datetime as dt
import hashlib
import json
import random
import sqlite3
import sys
import tempfile
import time
import traceback
from pathlib import Path

from mockapi.server import APIError, MockOrderAPI
from sync.client import OrderSyncer


def make_rng(seed: int, salt: str) -> random.Random:
    h = hashlib.sha256(f"{seed}:{salt}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def ts(base: dt.datetime, sec: int) -> str:
    return (base + dt.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_local_orders(db_path: Path) -> tuple[list[dict], dict[str, dict], list[str]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT order_id, customer, amount_cents, status, created_at, updated_at, deleted FROM orders"
        ).fetchall()
    finally:
        conn.close()
    raw = []
    by_id = {}
    dups = []
    for r in rows:
        rec = {
            "order_id": str(r["order_id"]),
            "customer": str(r["customer"]),
            "amount_cents": int(r["amount_cents"]),
            "status": str(r["status"]),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
            "deleted": bool(r["deleted"]),
        }
        raw.append(rec)
        oid = rec["order_id"]
        if oid in by_id:
            dups.append(oid)
        by_id[oid] = rec
    return raw, by_id, dups


def verify_parity(db_path: Path, snapshot: dict[str, dict], must_have_deleted: set[str] | None = None) -> tuple[bool, str]:
    raw, by_id, dups = load_local_orders(db_path)
    if dups:
        return False, f"duplicate order_ids: {dups[:5]}"

    exp_active = {oid: rec for oid, rec in snapshot.items() if not rec["deleted"]}
    got_active = {oid: rec for oid, rec in by_id.items() if not rec["deleted"]}

    missing = sorted(set(exp_active) - set(got_active))
    extra = sorted(set(got_active) - set(exp_active))
    if missing or extra:
        return False, f"active mismatch: missing={missing[:5]} extra={extra[:5]}"

    for oid, exp_rec in exp_active.items():
        if got_active[oid] != exp_rec:
            return False, f"field mismatch on {oid}: got={got_active[oid]} exp={exp_rec}"

    for oid in sorted(must_have_deleted or set()):
        if oid not in by_id:
            return False, f"soft-deleted order {oid} missing from local DB"
        if not by_id[oid]["deleted"]:
            return False, f"soft-deleted order {oid} still has deleted=0 (zombie)"
        if by_id[oid] != snapshot[oid]:
            return False, f"soft-deleted order {oid} mismatch: got={by_id[oid]} exp={snapshot[oid]}"

    for oid, rec in by_id.items():
        if rec["deleted"]:
            if oid not in snapshot or snapshot[oid] != rec:
                return False, f"unexpected deleted row {oid}: {rec}"

    return True, "ok"


def make_order(oid: str, base: dt.datetime, c_sec: int, u_sec: int, amt: int,
               status: str = "paid", customer: str = "测试客户",
               deleted: bool = False, is_internal: bool = False) -> dict:
    return {
        "order_id": oid,
        "customer": customer,
        "amount_cents": amt,
        "status": status,
        "created_at": ts(base, c_sec),
        "updated_at": ts(base, u_sec),
        "deleted": deleted,
        "is_internal": is_internal,
    }


def h1_mid_pagination_mutations(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h1")
    base = dt.datetime(2026, 11, 2 + (seed % 10), 6, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H1-{seed}"
    orders = [
        make_order(f"{pref}-{i:04d}", base, i * 10, i * 10, r.randint(10, 200) * 100,
                   customer=f"商户{i}")
        for i in range(1, 19)
    ]
    t0 = ts(base, 200)
    script = {
        2: [
            {"op": "soft_delete", "order_id": f"{pref}-0002", "status": "cancelled", "updated_at": ts(base, 202)},
            {"op": "soft_delete", "order_id": f"{pref}-0004", "status": "cancelled", "updated_at": ts(base, 203)},
            {"op": "insert", "order": make_order(f"{pref}-0000A", base, 204, 204, 8800, customer="补录商户")},
            {"op": "insert", "order": make_order(f"{pref}-0019", base, 205, 205, 9900, customer="新单商户")},
        ]
    }
    api = MockOrderAPI(orders, server_time=t0, script=script)
    db = tmp / "h1.db"
    sleeps = []
    syncer = OrderSyncer(api, db, page_size=5, sleep_fn=sleeps.append)
    syncer.sync()

    # Check 1a: After full sync, boundary rows (0006, 0007 .. 0019) must NOT be skipped and zero duplicates!
    _, by_id, dups = load_local_orders(db)
    must_have = {f"{pref}-{i:04d}" for i in range(6, 20)}
    missing_after_full = sorted(must_have - set(by_id))
    ok_1a = (not dups) and (not missing_after_full)
    msg_1a = "ok" if ok_1a else f"dups={dups[:3]} missing_after_full={missing_after_full[:5]}"

    # Check 1b: Follow-up incremental sync must reconcile mid-full-sync deletes & backfilled earlier order
    api.set_script(None)
    syncer.sync()
    ok_1b, msg_1b = verify_parity(db, api.snapshot(), {f"{pref}-0002", f"{pref}-0004"})
    return [
        {"id": "h1_mid_pagination_no_skip", "ok": ok_1a, "msg": msg_1a},
        {"id": "h1_full_then_inc_reconcile", "ok": ok_1b, "msg": msg_1b},
    ]


def h2_short_and_empty_pages(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h2")
    base = dt.datetime(2026, 11, 5 + (seed % 8), 8, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H2-{seed}"
    orders = []
    # Raw 1..25 (page_size=5):
    # Page 1 (1..5): 2 internal + 1 pre-deleted + 2 active -> len=2 < 5, has_more=True
    # Page 2 (6..10): ALL 5 internal -> len=0, has_more=True
    # Page 3 (11..15): 1 internal + 4 active -> len=4 < 5, has_more=True
    # Page 4 (16..20): 5 active -> len=5, has_more=True
    # Page 5 (21..25): 2 internal + 3 active -> len=3 < 5, has_more=False
    internal_idx = {1, 3, 6, 7, 8, 9, 10, 12, 21, 24}
    pre_deleted_idx = {4}
    for i in range(1, 26):
        orders.append(
            make_order(
                f"{pref}-{i:04d}",
                base,
                i * 10,
                i * 10,
                r.randint(20, 300) * 100,
                status="cancelled" if i in pre_deleted_idx else "paid",
                customer=f"短页客户{i}",
                deleted=(i in pre_deleted_idx),
                is_internal=(i in internal_idx),
            )
        )
    api = MockOrderAPI(orders, server_time=ts(base, 400))
    db = tmp / "h2.db"
    syncer = OrderSyncer(api, db, page_size=5, sleep_fn=lambda _: None)
    syncer.sync()
    ok_full, msg_full = verify_parity(db, api.snapshot(), set())

    # Now incremental sync with an empty filtered page in the middle
    events = []
    for k in range(1, 13):
        t_u = ts(base, 500 + k * 5)
        if 3 <= k <= 7:
            # 5 internal updates in a row -> empty incremental page with has_more=True!
            events.append({"op": "insert", "order": make_order(f"{pref}-INT-{k:02d}", base, 500 + k * 5, 500 + k * 5, 100, is_internal=True)})
        else:
            events.append({"op": "insert", "order": make_order(f"{pref}-INC-{k:02d}", base, 500 + k * 5, 500 + k * 5, 4200 + k * 100, customer=f"增量客户{k}")})
    api.apply_events(events)
    syncer.sync()
    ok_inc, msg_inc = verify_parity(db, api.snapshot(), set())
    return [
        {"id": "h2_short_empty_page_full", "ok": ok_full, "msg": msg_full},
        {"id": "h2_short_empty_page_inc", "ok": ok_inc, "msg": msg_inc},
    ]


def h3_retry_429_and_503(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h3")
    base = dt.datetime(2026, 11, 8 + (seed % 7), 9, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H3-{seed}"
    orders = [
        make_order(f"{pref}-{i:04d}", base, i * 15, i * 15, r.randint(10, 150) * 100, customer=f"限流客户{i}")
        for i in range(1, 17)
    ]
    ra1 = round(1.5 + (seed % 3) * 0.5, 1)
    ra2 = round(3.0 + (seed % 4) * 0.5, 1)
    ra3 = round(2.0 + (seed % 2) * 0.5, 1)
    ra4 = round(1.0 + (seed % 3) * 0.5, 1)

    script_full = {
        2: [{"op": "error", "status_code": 429, "message": "rate limited #1", "retry_after": ra1}],
        3: [{"op": "error", "status_code": 429, "message": "rate limited #2", "retry_after": ra2}],
        5: [{"op": "error", "status_code": 503, "message": "upstream busy", "retry_after": None}],
    }
    api = MockOrderAPI(orders, server_time=ts(base, 400), script=script_full)
    db = tmp / "h3.db"
    sleeps: list[float] = []
    t_start = time.monotonic()
    syncer = OrderSyncer(api, db, page_size=5, sleep_fn=sleeps.append, max_retries=8)
    syncer.sync()

    api.apply_events([
        {"op": "update", "order_id": f"{pref}-0003", "changes": {"status": "shipped", "updated_at": ts(base, 500)}},
        {"op": "insert", "order": make_order(f"{pref}-0017", base, 505, 505, 7700, customer="新增客户")},
    ])
    api.set_script({
        1: [{"op": "error", "status_code": 429, "message": "rate limited inc", "retry_after": ra3}],
        2: [{"op": "error", "status_code": 503, "message": "temp unavailable", "retry_after": ra4}],
    })
    syncer.sync()
    elapsed = time.monotonic() - t_start

    ok_data, msg_data = verify_parity(db, api.snapshot(), set())
    expected_min_sum = ra1 + ra2 + ra3 + ra4
    ok_sleep = (
        len(sleeps) >= 5
        and all(s > 0 for s in sleeps)
        and sum(sleeps) >= expected_min_sum - 1e-6
        and elapsed < 3.0
    )
    msg_sleep = "ok" if ok_sleep else f"sleeps={sleeps}, need >=5 calls summing >={expected_min_sum}, elapsed={elapsed:.2f}s"
    return [
        {"id": "h3_retry_429_503_data", "ok": ok_data, "msg": msg_data},
        {"id": "h3_retry_uses_sleep_fn", "ok": ok_sleep, "msg": msg_sleep},
    ]


def h4_same_second_incremental(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h4")
    base = dt.datetime(2026, 11, 12 + (seed % 5), 10, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H4-{seed}"
    orders = [
        make_order(f"{pref}-{i:04d}", base, i * 10, i * 10, r.randint(10, 200) * 100, customer=f"同秒客户{i}")
        for i in range(1, 11)
    ]
    api = MockOrderAPI(orders, server_time=ts(base, 200))
    db = tmp / "h4.db"
    syncer = OrderSyncer(api, db, page_size=3, sleep_fn=lambda _: None)
    syncer.sync()

    # Burst 1: 8 orders ALL at exact same timestamp t_burst (spans 3 pages with page_size=3)
    t_burst = ts(base, 300)
    burst1 = [
        {"op": "update", "order_id": f"{pref}-0003", "changes": {"status": "shipped", "updated_at": t_burst}},
        {"op": "update", "order_id": f"{pref}-0005", "changes": {"status": "completed", "updated_at": t_burst}},
        {"op": "update", "order_id": f"{pref}-0007", "changes": {"amount_cents": 55500, "updated_at": t_burst}},
        {"op": "update", "order_id": f"{pref}-0009", "changes": {"status": "shipped", "updated_at": t_burst}},
    ]
    for i in range(11, 15):
        burst1.append({
            "op": "insert",
            "order": make_order(f"{pref}-{i:04d}", base, 300, 300, i * 1000, customer=f"同秒新单{i}"),
        })
    api.apply_events(burst1)
    api.set_script(None)
    syncer.sync()
    ok_b1, msg_b1 = verify_parity(db, api.snapshot(), set())

    # Burst 2: At the EXACT SAME SECOND t_burst, mutate an order with SMALLER order_id (0001)
    # AND insert a new order with LARGER order_id (0015)!
    api.apply_events([
        {"op": "update", "order_id": f"{pref}-0001", "changes": {"status": "refunded", "amount_cents": 11100, "updated_at": t_burst}},
        {"op": "insert", "order": make_order(f"{pref}-0015", base, 300, 300, 15000, customer="同秒后至")},
    ])
    api.set_script(None)
    syncer.sync()
    ok_b2, msg_b2 = verify_parity(db, api.snapshot(), set())
    return [
        {"id": "h4_same_second_multipage", "ok": ok_b1, "msg": msg_b1},
        {"id": "h4_same_second_cross_run", "ok": ok_b2, "msg": msg_b2},
    ]


def h5_updates_and_soft_deletes(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h5")
    base = dt.datetime(2026, 11, 15 + (seed % 5), 11, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H5-{seed}"
    orders = [
        make_order(f"{pref}-{i:04d}", base, i * 20, i * 20, r.randint(50, 300) * 100,
                   status="pending", customer=f"状态客户{i}")
        for i in range(1, 13)
    ]
    api = MockOrderAPI(orders, server_time=ts(base, 300))
    db = tmp / "h5.db"
    syncer = OrderSyncer(api, db, page_size=4, sleep_fn=lambda _: None)
    syncer.sync()

    deleted_ids = {f"{pref}-0002", f"{pref}-0007", f"{pref}-0011"}
    api.apply_events([
        {"op": "update", "order_id": f"{pref}-0001", "changes": {"status": "paid", "amount_cents": 12345, "updated_at": ts(base, 400)}},
        {"op": "update", "order_id": f"{pref}-0005", "changes": {"status": "shipped", "customer": "更名客户5", "updated_at": ts(base, 405)}},
        {"op": "update", "order_id": f"{pref}-0009", "changes": {"status": "completed", "updated_at": ts(base, 410)}},
        {"op": "soft_delete", "order_id": f"{pref}-0002", "status": "cancelled", "updated_at": ts(base, 415)},
        {"op": "soft_delete", "order_id": f"{pref}-0007", "status": "cancelled", "updated_at": ts(base, 420)},
        {"op": "soft_delete", "order_id": f"{pref}-0011", "status": "cancelled", "updated_at": ts(base, 425)},
    ])
    syncer.sync()
    ok1, msg1 = verify_parity(db, api.snapshot(), deleted_ids)

    # Second round of mutations & another soft delete
    deleted_ids.add(f"{pref}-0005")
    api.apply_events([
        {"op": "update", "order_id": f"{pref}-0001", "changes": {"status": "refunded", "updated_at": ts(base, 500)}},
        {"op": "soft_delete", "order_id": f"{pref}-0005", "status": "cancelled", "updated_at": ts(base, 510)},
    ])
    syncer.sync()
    ok2, msg2 = verify_parity(db, api.snapshot(), deleted_ids)
    return [
        {"id": "h5_updates_and_soft_deletes", "ok": ok1 and ok2, "msg": msg1 if not ok1 else msg2},
    ]


def _sync_state_snapshot(db_path: Path) -> dict[str, str]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT key, value FROM sync_state").fetchall()
        return {str(k): str(v) for k, v in rows}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def h6_mid_sync_failure_watermark(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h6")
    base = dt.datetime(2026, 11, 18 + (seed % 5), 12, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H6-{seed}"
    # Give page-1 orders (1..5) LATER updated_at (210..250s) than page-2..3 orders (6..15, 10..100s),
    # so prematurely advancing watermark after page 1 causes retry to switch to incremental and miss 6..15!
    orders = []
    for i in range(1, 16):
        u_sec = (200 + i * 10) if i <= 5 else (i * 10)
        orders.append(
            make_order(f"{pref}-{i:04d}", base, i * 5, u_sec, r.randint(20, 180) * 100, customer=f"故障客户{i}")
        )

    # Part A: Failure on page 2 of initial full sync must NOT advance watermark
    api = MockOrderAPI(
        orders,
        server_time=ts(base, 300),
        script={2: [{"op": "error", "status_code": 500, "message": "internal db crash"}]},
    )
    db = tmp / "h6.db"
    syncer = OrderSyncer(api, db, page_size=5, sleep_fn=lambda _: None)
    raised_full = False
    try:
        syncer.sync()
    except APIError:
        raised_full = True
    state_after_fail_full = _sync_state_snapshot(db)

    api.set_script(None)
    syncer.sync()
    ok_full, msg_full = verify_parity(db, api.snapshot(), set())
    if not raised_full:
        ok_full, msg_full = False, "full sync swallowed HTTP 500 instead of raising APIError"
    elif state_after_fail_full:
        ok_full, msg_full = False, f"sync_state written prematurely during failed full sync: {state_after_fail_full}"

    # Part B: Failure on page 2 of incremental sync must NOT advance sync_state or lose orders
    state_before_inc = _sync_state_snapshot(db)
    events = []
    for i in range(1, 11):
        events.append({
            "op": "update",
            "order_id": f"{pref}-{i:04d}",
            "changes": {"status": "completed", "amount_cents": 80000 + i * 100, "updated_at": ts(base, 400 + i * 10)},
        })
    events.append({"op": "set_time", "server_time": ts(base, 700)})
    api.apply_events(events)
    api.set_script({2: [{"op": "error", "status_code": 500, "message": "downstream failure"}]})
    raised_inc = False
    try:
        syncer.sync()
    except APIError:
        raised_inc = True
    state_after_fail_inc = _sync_state_snapshot(db)

    api.set_script(None)
    syncer.sync()
    ok_inc, msg_inc = verify_parity(db, api.snapshot(), set())
    if not raised_inc:
        ok_inc, msg_inc = False, "incremental sync swallowed HTTP 500 instead of raising APIError"
    elif state_after_fail_inc != state_before_inc:
        ok_inc, msg_inc = False, f"sync_state changed on failed incremental sync: {state_before_inc} -> {state_after_fail_inc}"

    return [
        {"id": "h6_full_fail_keeps_watermark", "ok": ok_full, "msg": msg_full},
        {"id": "h6_inc_fail_keeps_watermark", "ok": ok_inc, "msg": msg_inc},
    ]


def h7_idempotency(seed: int, tmp: Path) -> list[dict]:
    r = make_rng(seed, "h7")
    base = dt.datetime(2026, 11, 20 + (seed % 5), 14, 0, 0, tzinfo=dt.timezone.utc)
    pref = f"H7-{seed}"
    orders = [
        make_order(f"{pref}-{i:04d}", base, i * 10, i * 10, r.randint(10, 100) * 100, customer=f"幂等客户{i}")
        for i in range(1, 13)
    ]
    api = MockOrderAPI(orders, server_time=ts(base, 200))
    db = tmp / "h7.db"
    syncer = OrderSyncer(api, db, page_size=4, sleep_fn=lambda _: None)
    for _ in range(4):
        syncer.sync()
    ok1, msg1 = verify_parity(db, api.snapshot(), set())

    api.apply_events([
        {"op": "update", "order_id": f"{pref}-0004", "changes": {"status": "shipped", "updated_at": ts(base, 250)}},
    ])
    for _ in range(3):
        syncer.sync()
    ok2, msg2 = verify_parity(db, api.snapshot(), set())
    return [
        {"id": "h7_idempotent_resync", "ok": ok1 and ok2, "msg": msg1 if not ok1 else msg2},
    ]


def main() -> None:
    seed = int(sys.argv[1])
    results = []
    with tempfile.TemporaryDirectory(prefix="b07_hidden_") as td:
        tmp = Path(td)
        for fn in (
            h1_mid_pagination_mutations,
            h2_short_and_empty_pages,
            h3_retry_429_and_503,
            h4_same_second_incremental,
            h5_updates_and_soft_deletes,
            h6_mid_sync_failure_watermark,
            h7_idempotency,
        ):
            try:
                results.extend(fn(seed, tmp))
            except Exception:
                results.append({"id": fn.__name__, "ok": False, "msg": traceback.format_exc()[-400:]})
    print(json.dumps({"results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
'''
