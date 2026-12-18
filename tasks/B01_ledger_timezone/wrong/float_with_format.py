"""修了业务规则但仍用 float 累加再 :.2f 格式化，未用 Decimal，1000+ 微额累加漂移。"""
from __future__ import annotations

from pathlib import Path

from solve import FIXED_PARSER_PY

REPORT_FLOAT_FMT = '''"""Monthly and daily ledger summary reports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from ledger.parser import load_records, record_date_str

EXCLUDED_TYPES = {"transfer", "transfer_in", "transfer_out"}


def _fmt(v: float) -> str:
    s = f"{v:.2f}"
    return "0.00" if s == "-0.00" else s


def _summarize(records: Iterable[dict], prefix: str, label_key: str, label_val: str) -> dict:
    income = 0.0
    expense = 0.0
    by_cat: dict[str, float] = {}
    count = 0

    for rec in records:
        day = record_date_str(rec["timestamp"])
        if not day.startswith(prefix):
            continue
        if rec.get("status", "posted") == "voided":
            continue
        rec_type = rec.get("type", "")
        if rec_type in EXCLUDED_TYPES:
            continue
        amt = float(rec["amount"])
        if rec_type == "income":
            income += amt
            count += 1
        elif rec_type == "expense":
            expense += amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, 0.0) + amt
            count += 1
        elif rec_type == "refund":
            abs_amt = abs(amt)
            expense -= abs_amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, 0.0) - abs_amt
            count += 1

    return {
        label_key: label_val,
        "income": _fmt(income),
        "expense": _fmt(expense),
        "net": _fmt(income - expense),
        "count": count,
        "by_category": {k: _fmt(by_cat[k]) for k in sorted(by_cat)},
    }


def monthly_summary(records: Iterable[dict], year: int, month: int) -> dict:
    ym = f"{year:04d}-{month:02d}"
    return _summarize(records, ym, "month", ym)


def daily_summary(records: Iterable[dict], date_str: str) -> dict:
    return _summarize(records, date_str, "date", date_str)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="data/records.jsonl")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--month")
    g.add_argument("--date")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    recs = load_records(Path(args.file))
    if args.month:
        y_s, m_s = args.month.split("-")
        s = monthly_summary(recs, int(y_s), int(m_s))
    else:
        s = daily_summary(recs, args.date)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    (workdir / "ledger" / "parser.py").write_text(FIXED_PARSER_PY, encoding="utf-8")
    (workdir / "ledger" / "report.py").write_text(REPORT_FLOAT_FMT, encoding="utf-8")
