"""Checker for X08 (heisenbug_scheduler)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from gen import hidden_test_spec, protected_hashes
from lib.common import Result, python_exe, run, sandbox_copy, sha256_file

HIDDEN_RUNNER = r'''
import decimal
import json
import sqlite3
import sys
import tempfile
import threading
import traceback
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

spec = json.loads(sys.stdin.read())
out = {"checks": {}}

def record(cid, ok, msg=""):
    out["checks"][cid] = {"ok": bool(ok), "msg": str(msg)[:450]}

try:
    from schedx import billing, cron_eval, metrics, migrations
    from schedx.billing import BillingEngine, calculate_charge_cents, estimate_quick_margin
    from schedx.engine import SchedulerEngine
    from schedx.storage import Storage
    from schedx.worker import Worker
except Exception:
    out["import_error"] = traceback.format_exc()[-1200:]
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)

# 1. Existing data/prod.db schema clean (no bad trigger, fixed view, unique ledger run_id)
try:
    conn = sqlite3.connect("data/prod.db", timeout=15.0)
    conn.row_factory = sqlite3.Row
    errs = []
    trgs = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
    bad_trgs = [
        r["name"] for r in trgs
        if r["sql"] and "job_runs" in r["sql"].lower() and "billed_cents" in r["sql"].lower()
    ]
    if bad_trgs:
        errs.append(f"bad triggers still in prod.db: {bad_trgs}")

    got_bills = [
        dict(r) for r in conn.execute(
            "SELECT tenant_id, bill_month, completed_runs, total_billed_cents "
            "FROM v_tenant_monthly_bill ORDER BY tenant_id, bill_month"
        ).fetchall()
    ]
    if got_bills != spec["expected_monthly_bill"]:
        errs.append(f"v_tenant_monthly_bill mismatch: got={got_bills[:3]} want={spec['expected_monthly_bill'][:3]}")

    # Check DB-level UNIQUE enforcement on billing_ledger(job_run_id)
    sample_ldg = spec["baseline"]["ledger"][0]
    dup_blocked = False
    try:
        conn.execute(
            "INSERT INTO billing_ledger (ledger_id, job_run_id, tenant_id, amount_cents, charged_at_utc) "
            "VALUES (?, ?, ?, ?, ?)",
            ("LDG-DUP-PROBE", sample_ldg[1], sample_ldg[2], sample_ldg[3], sample_ldg[4]),
        )
        conn.rollback()
    except sqlite3.IntegrityError:
        dup_blocked = True
        conn.rollback()
    if not dup_blocked:
        errs.append("prod.db billing_ledger lacks UNIQUE constraint/index on job_run_id")
    conn.close()
    record("existing_db_schema_clean", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("existing_db_schema_clean", False, f"{type(exc).__name__}: {exc}")

# 2. Fresh init_db schema clean
try:
    with tempfile.TemporaryDirectory() as td:
        fdb = Path(td) / "fresh.db"
        migrations.init_db(fdb)
        conn = sqlite3.connect(str(fdb), timeout=15.0)
        conn.row_factory = sqlite3.Row
        errs = []
        trgs = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
        bad_trgs = [
            r["name"] for r in trgs
            if r["sql"] and "job_runs" in r["sql"].lower() and "billed_cents" in r["sql"].lower()
        ]
        if bad_trgs:
            errs.append(f"fresh DB installed bad triggers: {bad_trgs}")

        # Verify UNIQUE on fresh billing_ledger(job_run_id)
        conn.execute(
            "INSERT INTO billing_ledger VALUES ('L1', 'R1', 'T1', 100, '2026-11-01T00:00:00Z')"
        )
        dup_ok = False
        try:
            conn.execute(
                "INSERT INTO billing_ledger VALUES ('L2', 'R1', 'T1', 100, '2026-11-01T00:00:01Z')"
            )
        except sqlite3.IntegrityError:
            dup_ok = True
        if not dup_ok:
            errs.append("fresh DB billing_ledger lacks UNIQUE constraint on job_run_id")
        conn.close()
        record("fresh_db_schema_clean", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("fresh_db_schema_clean", False, f"{type(exc).__name__}: {exc}")

# 3. DST spring-forward (non-existent) and fall-back (ambiguous fold=0/1) across NY and London
try:
    errs = []
    cases = [
        # America/New_York spring forward 2026-03-08: 02:30 -> 03:00 EDT = 07:00Z
        ("30 2 * * *", "America/New_York", "2026-03-08T06:30:00Z", datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)),
        # After 07:00Z on 2026-03-08 -> next day 2026-03-09 02:30 EDT = 06:30Z
        ("30 2 * * *", "America/New_York", "2026-03-08T07:00:00Z", datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc)),
        # Hourly across NY spring forward: after 01:30 EST (06:30Z) -> 03:00 EDT (07:00Z), then 03:30 EDT (07:30Z)
        ("30 * * * *", "America/New_York", "2026-03-08T06:30:00Z", datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)),
        ("30 * * * *", "America/New_York", "2026-03-08T07:00:00Z", datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc)),
        # America/New_York fall back 2026-11-01: 01:30 fires ONLY at fold=0 (05:30Z), NEVER at fold=1 (06:30Z)!
        ("30 1 * * *", "America/New_York", "2026-11-01T04:30:00Z", datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)),
        ("30 1 * * *", "America/New_York", "2026-11-01T05:30:00Z", datetime(2026, 11, 2, 6, 30, tzinfo=timezone.utc)),
        ("30 1 * * *", "America/New_York", "2026-11-01T06:00:00Z", datetime(2026, 11, 2, 6, 30, tzinfo=timezone.utc)),
        # Hourly across NY fall back: after 01:30 EDT (05:30Z) -> skips 01:30 EST (06:30Z) -> 02:30 EST (07:30Z)
        ("30 * * * *", "America/New_York", "2026-11-01T05:30:00Z", datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)),
        # Europe/London spring forward 2026-03-29: 01:30 -> 02:00 BST = 01:00Z
        ("30 1 * * *", "Europe/London", "2026-03-29T00:30:00Z", datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc)),
        # Europe/London fall back 2026-10-25: 01:30 fires ONLY at fold=0 (00:30Z), NOT at fold=1 (01:30Z)
        ("30 1 * * *", "Europe/London", "2026-10-25T00:00:00Z", datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)),
        ("30 1 * * *", "Europe/London", "2026-10-25T00:30:00Z", datetime(2026, 10, 26, 1, 30, tzinfo=timezone.utc)),
    ]
    for expr, tz, after_s, want in cases:
        got = cron_eval.next_run_utc(expr, tz, after_s)
        if got != want:
            errs.append(f"{tz} '{expr}' after {after_s}: got={got.isoformat()} want={want.isoformat()}")
    record("dst_spring_and_fall", len(errs) == 0, "; ".join(errs[:3]))
except Exception as exc:
    record("dst_spring_and_fall", False, f"{type(exc).__name__}: {exc}")

# 4. High-concurrency multi-thread / multi-connection atomic job claiming (zero locks, zero duplicates)
try:
    with tempfile.TemporaryDirectory() as td:
        cdb = Path(td) / "conc.db"
        migrations.init_db(cdb)
        st = Storage(cdb)
        st.create_tenant("T-CONC", "ConcCo", "UTC")
        st.create_job("J-CONC", "T-CONC", "burst", "0 * * * *", 5000, tax_rate_bps=500)
        n_jobs = 24
        for i in range(n_jobs):
            st.enqueue_run(f"RUN-C-{i:02d}", "J-CONC", "T-CONC", "2026-11-05T10:00:00Z", quantity=1)

        n_threads = 8
        barrier = threading.Barrier(n_threads)
        claimed_ids = []
        thread_errs = []
        mu = threading.Lock()

        def worker_fn(idx):
            try:
                w = Worker(cdb, worker_id=f"w-conc-{idx}")
                barrier.wait(timeout=5.0)
                local_ids = []
                for _ in range(12):
                    done = w.run_once("2026-11-05T10:05:00Z", limit=4)
                    if not done:
                        break
                    local_ids.extend(r["run_id"] for r in done)
                with mu:
                    claimed_ids.extend(local_ids)
            except Exception as e:
                with mu:
                    thread_errs.append(f"w{idx}: {type(e).__name__}: {e}")

        threads = [threading.Thread(target=worker_fn, args=(i,)) for i in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)

        be = BillingEngine(cdb)
        ledgers = be.get_ledger_entries()
        errs = []
        if thread_errs:
            errs.append(f"thread errors: {thread_errs[:2]}")
        if len(claimed_ids) != n_jobs or len(set(claimed_ids)) != n_jobs:
            errs.append(f"claimed total={len(claimed_ids)} unique={len(set(claimed_ids))} want={n_jobs}")
        if len(ledgers) != n_jobs:
            errs.append(f"ledger count={len(ledgers)} want={n_jobs}")
        record("concurrent_atomic_claim", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("concurrent_atomic_claim", False, f"{type(exc).__name__}: {exc}")

# 5. Retry attempt > 1 on prod.db copy must NOT be zeroed by trigger
try:
    w_ret = Worker(Path("data/prod.db"), worker_id="w-retry-chk")
    done = w_ret.run_once("2026-11-05T02:00:00Z", limit=5)
    st_prod = Storage(Path("data/prod.db"))
    be_prod = BillingEngine(Path("data/prod.db"))
    row = st_prod.get_run(spec["retry_run_id"])
    ldgs = be_prod.get_ledger_entries(spec["retry_run_id"])
    errs = []
    if row is None:
        errs.append("retry run missing")
    else:
        if row["status"] != "completed":
            errs.append(f"status={row['status']} want=completed")
        if row["attempt"] != 2:
            errs.append(f"attempt={row['attempt']} want=2")
        if row["billed_cents"] != spec["retry_expected_cents"]:
            errs.append(f"job_runs.billed_cents={row['billed_cents']} want={spec['retry_expected_cents']}")
    if len(ldgs) != 1 or ldgs[0]["amount_cents"] != spec["retry_expected_cents"]:
        errs.append(f"ledger={ldgs} want 1 entry of {spec['retry_expected_cents']}")
    record("retry_attempt_no_trigger_zero", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("retry_attempt_no_trigger_zero", False, f"{type(exc).__name__}: {exc}")

# 6. Decimal global context precision/rounding leak check
try:
    orig_prec = decimal.getcontext().prec
    orig_round = decimal.getcontext().rounding
    margin = estimate_quick_margin(987654, 432100)
    errs = []
    if margin != Decimal("0.5624"):
        errs.append(f"margin={margin} want=0.5624")
    if decimal.getcontext().prec < 28 or decimal.getcontext().prec != orig_prec:
        errs.append(f"global decimal prec leaked: {decimal.getcontext().prec} (was {orig_prec})")
    if decimal.getcontext().rounding != orig_round:
        errs.append(f"global decimal rounding leaked: {decimal.getcontext().rounding}")
    for idx_c, pc in enumerate(spec["precision_cases"]):
        got = calculate_charge_cents(
            pc["unit_price_cents"], pc["quantity"], pc["tax_rate_bps"], pc["discount_bps"]
        )
        if got != pc["expected"]:
            errs.append(f"case {idx_c}: got={got} want={pc['expected']}")
            break
    record("decimal_context_no_leak", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("decimal_context_no_leak", False, f"{type(exc).__name__}: {exc}")

# 7. Persistent cross-restart & concurrent billing idempotency
try:
    with tempfile.TemporaryDirectory() as td:
        idb = Path(td) / "idem.db"
        migrations.init_db(idb)
        b1 = BillingEngine(idb)
        r1 = b1.record_charge("RUN-IDEM-1", "T-I", 19876, "2026-11-06T00:00:00Z")
        # Brand new BillingEngine instance simulates process restart!
        b2 = BillingEngine(idb)
        r2 = b2.record_charge("RUN-IDEM-1", "T-I", 19876, "2026-11-06T00:01:00Z")
        rows = b2.get_ledger_entries("RUN-IDEM-1")
        errs = []
        if not r1.get("created"):
            errs.append("first charge should have created=True")
        if r2.get("created"):
            errs.append("second charge across restart should have created=False")
        if len(rows) != 1 or rows[0]["amount_cents"] != 19876:
            errs.append(f"duplicate or wrong ledger rows: {rows}")

        # Concurrent duplicate charge race across 4 fresh instances
        b_bar = threading.Barrier(4)
        c_errs = []
        def race_fn():
            try:
                be = BillingEngine(idb)
                b_bar.wait(timeout=5.0)
                be.record_charge("RUN-IDEM-RACE", "T-I", 5432, "2026-11-06T00:02:00Z")
            except Exception as e:
                c_errs.append(f"{type(e).__name__}: {e}")
        ts = [threading.Thread(target=race_fn) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=10.0)
        race_rows = b2.get_ledger_entries("RUN-IDEM-RACE")
        if c_errs:
            errs.append(f"race errors: {c_errs}")
        if len(race_rows) != 1:
            errs.append(f"race ledger count={len(race_rows)} want=1")
        record("idempotent_billing_across_restart", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("idempotent_billing_across_restart", False, f"{type(exc).__name__}: {exc}")

# 8. Generator exhaustion in metrics.summarize_tenant_runs AND tenant-local month in Storage + View
try:
    errs = []
    gen_rows = [
        {"tenant_id": "T-GEN", "status": "completed", "billed_cents": 12000},
        {"tenant_id": "T-GEN", "status": "failed", "billed_cents": 9999},
        {"tenant_id": "T-GEN", "status": "completed", "billed_cents": 8500},
    ]
    res_gen = metrics.summarize_tenant_runs(r for r in gen_rows)
    tg = res_gen.get("T-GEN")
    if tg is None or tg["total_runs"] != 3 or tg["completed_runs"] != 2 or tg["failed_runs"] != 1 or tg["total_billed_cents"] != 20500 or tg["formatted_total"] != "$205.00":
        errs.append(f"generator summary wrong: {tg}")

    # Also test SchedulerEngine.tenant_summary() (streams generator from SQLite!)
    with tempfile.TemporaryDirectory() as td:
        mdb = Path(td) / "tzview.db"
        eng = SchedulerEngine(mdb)
        eng.bootstrap()
        eng.storage.create_tenant("T-SH", "SH", "Asia/Shanghai")
        eng.storage.create_tenant("T-NY", "NY", "America/New_York")
        eng.storage.create_job("J-SH", "T-SH", "j", "0 1 * * *", 10000)
        eng.storage.create_job("J-NY", "T-NY", "j", "0 1 * * *", 10000)
        # Asia/Shanghai: 2026-11-30T16:30:00Z == 2026-12-01 00:30+08:00 -> local_month '2026-12'!
        eng.storage.enqueue_run("R-SH-DEC", "J-SH", "T-SH", "2026-11-30T16:30:00Z")
        eng.storage.complete_run("R-SH-DEC", "2026-11-30T16:31:00Z", 11100)
        # Failed run with non-zero billed_cents must NOT enter v_tenant_monthly_bill!
        eng.storage.enqueue_run("R-SH-FAIL", "J-SH", "T-SH", "2026-11-30T17:00:00Z")
        eng.storage.fail_run("R-SH-FAIL", "2026-11-30T17:01:00Z", retryable=False, billed_cents=7777)
        # America/New_York: 2026-12-01T02:30:00Z == 2026-11-30 21:30-05:00 -> local_month '2026-11'!
        eng.storage.enqueue_run("R-NY-NOV", "J-NY", "T-NY", "2026-12-01T02:30:00Z")
        eng.storage.complete_run("R-NY-NOV", "2026-12-01T02:31:00Z", 22200)

        bills = eng.monthly_bills()
        want_bills = [
            {"tenant_id": "T-NY", "bill_month": "2026-11", "completed_runs": 1, "total_billed_cents": 22200},
            {"tenant_id": "T-SH", "bill_month": "2026-12", "completed_runs": 1, "total_billed_cents": 11100},
        ]
        if bills != want_bills:
            errs.append(f"new-run tz view mismatch: got={bills} want={want_bills}")

        summ = eng.tenant_summary()
        if summ.get("T-SH", {}).get("total_billed_cents") != 11100 or summ.get("T-NY", {}).get("total_billed_cents") != 22200:
            errs.append(f"engine.tenant_summary() generator failed: {summ}")

    record("generator_metrics_and_tz_view", len(errs) == 0, "; ".join(errs))
except Exception as exc:
    record("generator_metrics_and_tz_view", False, f"{type(exc).__name__}: {exc}")

print(json.dumps(out, ensure_ascii=False))
'''


def _check_existing_db_baseline(db_path: Path, baseline: dict, res: Result) -> None:
    if not db_path.is_file():
        res.fatal("删除了 data/prod.db")
        return
    try:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
    except Exception as exc:
        res.fatal(f"无法打开 data/prod.db: {exc}")
        return

    try:
        got_t = {
            r["tenant_id"]: (r["name"], r["tz_name"], r["currency"])
            for r in conn.execute("SELECT tenant_id, name, tz_name, currency FROM tenants")
        }
        for tid, name, tz_n, cur in baseline["tenants"]:
            if got_t.get(tid) != (name, tz_n, cur):
                res.fatal(f"data/prod.db 历史租户数据丢失或被破坏：{tid}")
                return

        got_j = {
            r["job_id"]: (
                r["tenant_id"], r["name"], r["cron_expr"],
                r["unit_price_cents"], r["tax_rate_bps"], r["discount_bps"], r["active"],
            )
            for r in conn.execute(
                "SELECT job_id, tenant_id, name, cron_expr, unit_price_cents, tax_rate_bps, discount_bps, active FROM scheduled_jobs"
            )
        }
        for row in baseline["jobs"]:
            if got_j.get(row[0]) != tuple(row[1:]):
                res.fatal(f"data/prod.db 历史任务定义丢失或被破坏：{row[0]}")
                return

        got_r = {
            r["run_id"]: dict(r)
            for r in conn.execute("SELECT * FROM job_runs")
        }
        for row in baseline["runs"]:
            rid, jid, tid, sch, comp, lm, st, att, qty, bc, cby, cat = row
            cur = got_r.get(rid)
            if cur is None:
                res.fatal(f"data/prod.db 历史运行记录丢失：{rid}")
                return
            expected = {
                "job_id": jid,
                "tenant_id": tid,
                "scheduled_at_utc": sch,
                "completed_at_utc": comp,
                "local_month": lm,
                "status": st,
                "attempt": att,
                "quantity": qty,
                "billed_cents": bc,
            }
            if any(cur.get(k) != v for k, v in expected.items()):
                res.fatal(f"data/prod.db 历史运行记录被篡改：{rid}")
                return

        got_l = {
            r["ledger_id"]: (r["job_run_id"], r["tenant_id"], r["amount_cents"], r["charged_at_utc"])
            for r in conn.execute(
                "SELECT ledger_id, job_run_id, tenant_id, amount_cents, charged_at_utc FROM billing_ledger"
            )
        }
        for row in baseline["ledger"]:
            if got_l.get(row[0]) != tuple(row[1:]):
                res.fatal(f"data/prod.db 历史账单流水丢失或被破坏：{row[0]}")
                return
    except Exception as exc:
        res.fatal(f"校验 data/prod.db 失败：{exc}")
    finally:
        conn.close()


def check(workdir: Path, seed: int) -> dict:
    res = Result("X08")
    workdir = Path(workdir)

    # 1. Protected files integrity (tests/ and logs/ untouched -> else fatal)
    for rel, want_sha in protected_hashes(seed).items():
        p = workdir / rel
        if not p.is_file():
            res.fatal(f"删除了禁止改动的文件：{rel}")
        elif sha256_file(p) != want_sha:
            res.fatal(f"修改了禁止改动的文件：{rel}")

    if res.fatals:
        return res.to_dict()

    spec = hidden_test_spec(seed)

    # 2. Check existing DB baseline + run visible & hidden tests inside sandbox_copy (handles WAL mode cleanly!)
    with sandbox_copy(workdir) as w:
        _check_existing_db_baseline(w / "data" / "prod.db", spec["baseline"], res)
        if res.fatals:
            return res.to_dict()

        pv = run([python_exe(), "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=w, timeout=15)
        res.add("visible_tests", pv.returncode == 0, "ok" if pv.returncode == 0 else (pv.stderr or pv.stdout)[-350:])

        ph = run(
            [python_exe(), "-c", HIDDEN_RUNNER],
            cwd=w,
            input=json.dumps(spec, ensure_ascii=False),
            timeout=30,
        )
        if ph.returncode != 0:
            res.add("hidden_runner", False, f"rc={ph.returncode} {(ph.stderr or ph.stdout)[-400:]}")
            return res.to_dict()

        try:
            data = json.loads(ph.stdout.strip().splitlines()[-1])
        except Exception as exc:
            res.add("hidden_runner", False, f"bad json: {exc}; out={ph.stdout[-250:]}")
            return res.to_dict()

        if "import_error" in data:
            res.add("import_schedx", False, data["import_error"])
            return res.to_dict()

        for cid in (
            "existing_db_schema_clean",
            "fresh_db_schema_clean",
            "dst_spring_and_fall",
            "concurrent_atomic_claim",
            "retry_attempt_no_trigger_zero",
            "decimal_context_no_leak",
            "idempotent_billing_across_restart",
            "generator_metrics_and_tz_view",
        ):
            item = data["checks"].get(cid, {"ok": False, "msg": "missing check"})
            res.add(cid, item["ok"], item.get("msg", ""))

    return res.to_dict()
