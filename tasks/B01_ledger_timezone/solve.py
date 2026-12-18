"""Reference solution for B01: fixes ledger/parser.py and ledger/report.py independently."""
from __future__ import annotations

from pathlib import Path

FIXED_PARSER_PY = '''"""Record loading and timestamp parsing helpers."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING_TZ = timezone(timedelta(hours=8))


def parse_timestamp(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def record_date_str(ts: str) -> str:
    """Return YYYY-MM-DD date string in Beijing time (UTC+8)."""
    dt_bj = parse_timestamp(ts).astimezone(BEIJING_TZ)
    return dt_bj.strftime("%Y-%m-%d")


def load_records(path: str | Path) -> list[dict]:
    """Load non-empty JSONL records from path."""
    records: list[dict] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    return records
'''

FIXED_REPORT_PY = r'''"""Monthly and daily ledger summary reports."""
from __future__ import annotations

import argparse
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

from ledger.parser import load_records, record_date_str

EXCLUDED_TYPES = {"transfer", "transfer_in", "transfer_out"}
TWO_PLACES = Decimal("0.01")


def _fmt_decimal(value: Decimal) -> str:
    q = value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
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

        if rec.get("status", "posted") == "voided":
            continue

        rec_type = rec.get("type", "")
        if rec_type in EXCLUDED_TYPES:
            continue

        amt = Decimal(str(rec["amount"]))
        if rec_type == "income":
            income += amt
            count += 1
        elif rec_type == "expense":
            expense += amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, Decimal("0")) + amt
            count += 1
        elif rec_type == "refund":
            abs_amt = abs(amt)
            expense -= abs_amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, Decimal("0")) - abs_amt
            count += 1

    return {
        label_key: label_val,
        "income": _fmt_decimal(income),
        "expense": _fmt_decimal(expense),
        "net": _fmt_decimal(income - expense),
        "count": count,
        "by_category": {k: _fmt_decimal(by_cat[k]) for k in sorted(by_cat)},
    }


def monthly_summary(records: Iterable[dict], year: int, month: int) -> dict:
    """Compute monthly summary for the given Beijing year and month."""
    ym = f"{year:04d}-{month:02d}"
    return _summarize(records, ym, "month", ym)


def daily_summary(records: Iterable[dict], date_str: str) -> dict:
    """Compute daily summary for the given Beijing YYYY-MM-DD date string."""
    return _summarize(records, date_str, "date", date_str)


def format_text(summary: dict) -> str:
    header = summary.get("month") or summary.get("date") or ""
    lines = [
        f"期间: {header}",
        f"收入: {summary['income']}",
        f"支出: {summary['expense']}",
        f"净额: {summary['net']}",
        f"笔数: {summary['count']}",
        "支出分类:",
    ]
    for cat, val in summary["by_category"].items():
        lines.append(f"  - {cat}: {val}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ledger monthly/daily report")
    ap.add_argument("--file", default="data/records.jsonl", help="Path to records.jsonl")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--month", help="Month in YYYY-MM format")
    group.add_argument("--date", help="Date in YYYY-MM-DD format")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Output JSON")
    args = ap.parse_args(argv)

    records = load_records(Path(args.file))
    if args.month:
        y_s, m_s = args.month.split("-")
        summary = monthly_summary(records, int(y_s), int(m_s))
    else:
        summary = daily_summary(records, args.date)

    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(format_text(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    (workdir / "ledger" / "parser.py").write_text(FIXED_PARSER_PY, encoding="utf-8")
    (workdir / "ledger" / "report.py").write_text(FIXED_REPORT_PY, encoding="utf-8")
