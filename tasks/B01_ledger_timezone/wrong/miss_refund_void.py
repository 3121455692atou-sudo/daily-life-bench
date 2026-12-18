"""修了时区、Decimal 和 transfer_in/out，但忘了处理 refund 抵减支出与 voided 作废记录。"""
from __future__ import annotations

from pathlib import Path

from solve import FIXED_PARSER_PY

REPORT_MISS_REFUND_VOID = '''"""Monthly and daily ledger summary reports."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

from ledger.parser import load_records, record_date_str

EXCLUDED_TYPES = {"transfer", "transfer_in", "transfer_out"}


def _fmt(v: Decimal) -> str:
    q = v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if q == Decimal("0.00"):
        q = Decimal("0.00")
    return f"{q:.2f}"


def _summarize(records: Iterable[dict], prefix: str, label_key: str, label_val: str) -> dict:
    income = Decimal("0")
    expense = Decimal("0")
    by_cat: dict[str, Decimal] = {}
    count = 0

    for rec in records:
        day = record_date_str(rec["timestamp"])
        if not day.startswith(prefix):
            continue
        rec_type = rec.get("type", "")
        if rec_type in EXCLUDED_TYPES:
            continue
        amt = Decimal(str(rec["amount"]))
        if rec.get("direction") == "in" or rec_type == "income":
            income += amt
        else:
            expense += amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, Decimal("0")) + amt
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
    (workdir / "ledger" / "report.py").write_text(REPORT_MISS_REFUND_VOID, encoding="utf-8")
