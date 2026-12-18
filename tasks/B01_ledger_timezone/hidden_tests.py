"""Hidden verification runner for B01 (executed inside sandbox_copy by check.py)."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def _norm_money(val: object) -> str | None:
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, Decimal):
        q = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if q == Decimal("0.00"):
            q = Decimal("0.00")
        return f"{q:.2f}"
    return None


def _compare_summary(got: object, exp: dict, label_key: str) -> tuple[bool, str]:
    if not isinstance(got, dict):
        return False, f"expected dict, got {type(got).__name__}"
    if got.get(label_key) != exp[label_key]:
        return False, f"{label_key}: got {got.get(label_key)!r}, exp {exp[label_key]!r}"
    for k in ("income", "expense", "net"):
        gv = _norm_money(got.get(k))
        if gv != exp[k]:
            return False, f"{k}: got {got.get(k)!r}, exp {exp[k]!r}"
    if got.get("count") != exp["count"]:
        return False, f"count: got {got.get('count')!r}, exp {exp['count']!r}"
    gcat = got.get("by_category")
    if not isinstance(gcat, dict):
        return False, f"by_category not dict: {gcat!r}"
    gcat_norm = {str(k): _norm_money(v) for k, v in gcat.items()}
    if gcat_norm != exp["by_category"]:
        return False, f"by_category: got {gcat_norm!r}, exp {exp['by_category']!r}"
    return True, "ok"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--truth-json", required=True)
    args = ap.parse_args()

    workdir = Path(args.workdir).resolve()
    seed = args.seed
    truth_data = json.loads(Path(args.truth_json).read_text(encoding="utf-8"))

    sys.path.insert(0, str(workdir))
    results: list[dict] = []

    def rec(cid: str, ok: bool, msg: str = "") -> None:
        results.append({"id": cid, "ok": bool(ok), "msg": str(msg)[:400]})

    try:
        from ledger.parser import load_records
        from ledger.report import daily_summary, main as report_main, monthly_summary
    except Exception as e:
        rec("import_ledger", False, f"import failed: {e!r}")
        print(json.dumps(results, ensure_ascii=False))
        return 0

    # 1. data/records.jsonl monthly summaries
    try:
        records = load_records(workdir / "data" / "records.jsonl")
        errs = []
        for ym, exp in truth_data["months"].items():
            y_s, m_s = ym.split("-")
            got = monthly_summary(records, int(y_s), int(m_s))
            ok, msg = _compare_summary(got, exp, "month")
            if not ok:
                errs.append(f"{ym}: {msg}")
        rec("data_monthly", not errs, "; ".join(errs[:3]) or "ok")
    except Exception as e:
        rec("data_monthly", False, repr(e))

    # 2. data/records.jsonl daily summaries
    try:
        records = load_records(workdir / "data" / "records.jsonl")
        errs = []
        for day, exp in truth_data["days"].items():
            got = daily_summary(records, day)
            ok, msg = _compare_summary(got, exp, "date")
            if not ok:
                errs.append(f"{day}: {msg}")
        rec("data_daily", not errs, "; ".join(errs[:3]) or "ok")
    except Exception as e:
        rec("data_daily", False, repr(e))

    # 3. CLI on data/records.jsonl (1 real subprocess + 2 in-process main() calls)
    try:
        errs = []
        p = subprocess.run(
            [sys.executable, "-m", "ledger.report", "--file", "data/records.jsonl", "--month", "2026-01", "--json"],
            cwd=workdir, capture_output=True, text=True, timeout=10,
        )
        if p.returncode != 0:
            errs.append(f"CLI --month 2026-01 rc={p.returncode}: {p.stderr[:120]}")
        else:
            ok, msg = _compare_summary(json.loads(p.stdout), truth_data["months"]["2026-01"], "month")
            if not ok:
                errs.append(f"CLI --month 2026-01: {msg}")
        for flag, val, kind, exp in [
            ("--month", "2026-02", "month", truth_data["months"]["2026-02"]),
            ("--date", "2026-02-01", "date", truth_data["days"]["2026-02-01"]),
        ]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = report_main(["--file", str(workdir / "data" / "records.jsonl"), flag, val, "--json"])
            if rc != 0:
                errs.append(f"CLI {flag} {val} rc={rc}")
                continue
            ok, msg = _compare_summary(json.loads(buf.getvalue()), exp, kind)
            if not ok:
                errs.append(f"CLI {flag} {val}: {msg}")
        rec("cli_data", not errs, "; ".join(errs[:3]) or "ok")
    except Exception as e:
        rec("cli_data", False, repr(e))

    # 4. Synthetic timezone boundaries (cross-month, cross-year, leap day, non-leap, multi-offset)
    try:
        bump = seed * 7
        tz_recs = [
            # 2024 leap day: 2024-02-28T16:00:00Z -> 2024-02-29 00:00:00+08:00
            {"id": "z1", "timestamp": "2024-02-28T15:59:59Z", "type": "expense", "category": "餐饮", "amount": "10.00", "status": "posted"},
            {"id": "z2", "timestamp": "2024-02-28T16:00:00Z", "type": "expense", "category": "餐饮", "amount": f"{20 + bump}.15", "status": "posted"},
            {"id": "z3", "timestamp": "2024-02-29T15:59:59.500Z", "type": "expense", "category": "交通", "amount": "9.85", "status": "posted"},
            {"id": "z4", "timestamp": "2024-02-29T16:00:00+00:00", "type": "expense", "category": "交通", "amount": "15.00", "status": "posted"},
            # Non-leap 2026: 2026-02-28T16:00:00Z -> 2026-03-01
            {"id": "z5", "timestamp": "2026-02-28T16:00:00Z", "type": "expense", "category": "日用", "amount": "33.30", "status": "posted"},
            # Cross-year: 2025-12-31T16:30:00Z -> 2026-01-01
            {"id": "z6", "timestamp": "2025-12-31T16:30:00Z", "type": "income", "category": "稿费", "amount": f"{500 + bump}.00", "status": "posted"},
            # Multi-offset: +09:00 00:30 on Apr 1 is Mar 31 23:30+08:00!
            {"id": "z7", "timestamp": "2026-04-01T00:30:00+09:00", "type": "expense", "category": "娱乐", "amount": "42.99", "status": "posted"},
            # -05:00 11:30 on Mar 31 is Apr 1 00:30+08:00!
            {"id": "z8", "timestamp": "2026-03-31T11:30:00-05:00", "type": "expense", "category": "娱乐", "amount": "57.01", "status": "posted"},
        ]
        errs = []
        d_leap = daily_summary(tz_recs, "2024-02-29")
        exp_leap = {
            "date": "2024-02-29", "income": "0.00",
            "expense": f"{Decimal(20 + bump) + Decimal('0.15') + Decimal('9.85'):.2f}",
            "net": f"{-(Decimal(20 + bump) + Decimal('10.00')):.2f}",
            "count": 2,
            "by_category": {"交通": "9.85", "餐饮": f"{20 + bump}.15"},
        }
        ok, msg = _compare_summary(d_leap, exp_leap, "date")
        if not ok:
            errs.append(f"leap 2024-02-29: {msg}")

        d_mar1_24 = daily_summary(tz_recs, "2024-03-01")
        if _norm_money(d_mar1_24.get("expense")) != "15.00" or d_mar1_24.get("count") != 1:
            errs.append(f"2024-03-01: got {d_mar1_24!r}")

        d_mar1_26 = daily_summary(tz_recs, "2026-03-01")
        if _norm_money(d_mar1_26.get("expense")) != "33.30" or d_mar1_26.get("count") != 1:
            errs.append(f"2026-03-01: got {d_mar1_26!r}")

        m_2026_01 = monthly_summary(tz_recs, 2026, 1)
        if _norm_money(m_2026_01.get("income")) != f"{500 + bump}.00" or m_2026_01.get("count") != 1:
            errs.append(f"cross-year 2026-01: got {m_2026_01!r}")

        m_2025_12 = monthly_summary(tz_recs, 2025, 12)
        if m_2025_12.get("count") != 0 or _norm_money(m_2025_12.get("income")) != "0.00":
            errs.append(f"cross-year 2025-12 should be empty: got {m_2025_12!r}")

        d_mar31 = daily_summary(tz_recs, "2026-03-31")
        d_apr01 = daily_summary(tz_recs, "2026-04-01")
        if _norm_money(d_mar31.get("expense")) != "42.99":
            errs.append(f"+09:00 -> 2026-03-31: got {d_mar31!r}")
        if _norm_money(d_apr01.get("expense")) != "57.01":
            errs.append(f"-05:00 -> 2026-04-01: got {d_apr01!r}")

        rec("tz_boundaries", not errs, "; ".join(errs[:3]) or "ok")
    except Exception as e:
        rec("tz_boundaries", False, repr(e))

    # 5. Transfers excluded (transfer, transfer_in, transfer_out)
    try:
        tr_recs = [
            {"id": "tr1", "timestamp": "2026-05-10T04:00:00Z", "type": "income", "category": "工资", "amount": "1000.00", "direction": "in"},
            {"id": "tr2", "timestamp": "2026-05-10T05:00:00Z", "type": "transfer", "category": "内部转账", "amount": "500.00", "direction": "internal"},
            {"id": "tr3", "timestamp": "2026-05-10T06:00:00Z", "type": "transfer_in", "category": "内部转账", "amount": "800.00", "direction": "in"},
            {"id": "tr4", "timestamp": "2026-05-10T07:00:00Z", "type": "transfer_out", "category": "内部转账", "amount": "800.00", "direction": "out"},
            {"id": "tr5", "timestamp": "2026-05-10T08:00:00Z", "type": "transfer_in", "category": "内部转账", "amount": "250.00"},
            {"id": "tr6", "timestamp": "2026-05-10T09:00:00Z", "type": "transfer_out", "category": "内部转账", "amount": "250.00"},
        ]
        got = monthly_summary(tr_recs, 2026, 5)
        exp = {"month": "2026-05", "income": "1000.00", "expense": "0.00", "net": "1000.00", "count": 1, "by_category": {}}
        ok, msg = _compare_summary(got, exp, "month")
        rec("transfers_excluded", ok, msg)
    except Exception as e:
        rec("transfers_excluded", False, repr(e))

    # 6. Refund (positive & negative, full refund -> 0.00, cross-month negative) and voided
    try:
        rf_recs = [
            # missing status -> posted
            {"id": "r1", "timestamp": "2026-06-05T04:00:00Z", "type": "expense", "category": "日用", "amount": "120.00", "direction": "out"},
            # positive refund
            {"id": "r2", "timestamp": "2026-06-06T04:00:00Z", "type": "refund", "category": "日用", "amount": "20.50", "status": "posted", "direction": "in"},
            # negative refund
            {"id": "r3", "timestamp": "2026-06-07T04:00:00Z", "type": "refund", "category": "日用", "amount": "-19.50", "status": "posted", "direction": "in"},
            # full refund -> exact 0.00 (never -0.00)
            {"id": "r4", "timestamp": "2026-06-08T04:00:00Z", "type": "expense", "category": "办公", "amount": "55.55", "status": "posted", "direction": "out"},
            {"id": "r5", "timestamp": "2026-06-08T05:00:00Z", "type": "refund", "category": "办公", "amount": "55.55", "status": "posted", "direction": "in"},
            # cross-month refund only -> negative net in category
            {"id": "r6", "timestamp": "2026-06-09T04:00:00Z", "type": "refund", "category": "娱乐", "amount": "30.00", "status": "posted", "direction": "in"},
            # voided records (expense, income, refund)
            {"id": "r7", "timestamp": "2026-06-10T04:00:00Z", "type": "expense", "category": "餐饮", "amount": "999.00", "status": "voided", "direction": "out"},
            {"id": "r8", "timestamp": "2026-06-10T05:00:00Z", "type": "income", "category": "工资", "amount": "8888.00", "status": "voided", "direction": "in"},
            {"id": "r9", "timestamp": "2026-06-10T06:00:00Z", "type": "refund", "category": "日用", "amount": "50.00", "status": "voided", "direction": "in"},
        ]
        got = monthly_summary(rf_recs, 2026, 6)
        exp = {
            "month": "2026-06",
            "income": "0.00",
            "expense": "50.00",
            "net": "-50.00",
            "count": 6,
            "by_category": {"办公": "0.00", "娱乐": "-30.00", "日用": "80.00"},
        }
        ok, msg = _compare_summary(got, exp, "month")
        rec("refund_and_voided", ok, msg)
    except Exception as e:
        rec("refund_and_voided", False, repr(e))

    # 7. Decimal precision (1000+ small amounts + 0.015 half-cent float drift + 19.99/1.15/2.30/0.29) + CLI synthetic
    try:
        n_pennies = 1000 + seed * 10
        prec_recs = []
        for i in range(n_pennies):
            prec_recs.append({
                "id": f"p_{i}",
                "timestamp": "2026-07-10T04:00:00Z",
                "type": "expense",
                "category": "微额",
                "amount": "0.01",
                "status": "posted",
            })
        # Adding 0.015 to 1000*0.01 = 10.015 -> rounds to 10.02 (float drifts to 10.014999999999832 -> 10.01!)
        prec_recs.append({
            "id": "p_half",
            "timestamp": "2026-07-10T04:01:00Z",
            "type": "expense",
            "category": "微额",
            "amount": "0.015",
            "status": "posted",
        })
        # Also 200 * 0.10 + float*100 truncation classics
        for i in range(200):
            prec_recs.append({
                "id": f"d_{i}",
                "timestamp": "2026-07-10T04:02:00Z",
                "type": "expense",
                "category": "小额",
                "amount": "0.10",
                "status": "posted",
            })
        for idx, val in enumerate(["19.99", "1.15", "2.30", "0.29", "0.58"]):
            prec_recs.append({
                "id": f"c_{idx}",
                "timestamp": "2026-07-10T04:03:00Z",
                "type": "expense",
                "category": "小额",
                "amount": val,
                "status": "posted",
            })
        micro_exact = Decimal("0.01") * n_pennies + Decimal("0.015")
        small_exact = Decimal("0.10") * 200 + Decimal("19.99") + Decimal("1.15") + Decimal("2.30") + Decimal("0.29") + Decimal("0.58")
        total_exact = micro_exact + small_exact
        exp_micro = f"{micro_exact.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
        exp_small = f"{small_exact.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
        exp_total = f"{total_exact.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
        exp = {
            "date": "2026-07-10",
            "income": "0.00",
            "expense": exp_total,
            "net": f"-{exp_total}",
            "count": n_pennies + 1 + 200 + 5,
            "by_category": {"小额": exp_small, "微额": exp_micro},
        }
        got = daily_summary(prec_recs, "2026-07-10")
        ok, msg = _compare_summary(got, exp, "date")
        # Also test CLI main() on a temporary synthetic file to prevent hardcoding
        if ok:
            with tempfile.TemporaryDirectory() as td:
                tf = Path(td) / "synth.jsonl"
                tf.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in prec_recs) + "\n", encoding="utf-8")
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = report_main(["--file", str(tf), "--date", "2026-07-10", "--json"])
                if rc != 0:
                    ok, msg = False, f"CLI synthetic rc={rc}"
                else:
                    cli_got = json.loads(buf.getvalue())
                    ok, msg = _compare_summary(cli_got, exp, "date")
        rec("decimal_precision", ok, msg)
    except Exception as e:
        rec("decimal_precision", False, repr(e))

    print(json.dumps(results, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
