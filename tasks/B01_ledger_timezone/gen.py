"""Generator for B01: ledger timezone, transfer_in/out, refund/voided, Decimal precision."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))
EST = dt.timezone(dt.timedelta(hours=-5))

EXPENSE_CATS = ["餐饮", "交通", "日用", "住房", "娱乐", "办公"]
INCOME_CATS = ["工资", "稿费", "理财收益"]


def _fmt_money(d: Decimal) -> str:
    q = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if q == Decimal("0.00"):
        q = Decimal("0.00")
    return f"{q:.2f}"


def _format_ts(t_utc: dt.datetime, style: str) -> str:
    if style == "Z":
        return t_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if style == "+00:00":
        return t_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    if style == "+08:00":
        return t_utc.astimezone(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    if style == "-05:00":
        return t_utc.astimezone(EST).strftime("%Y-%m-%dT%H:%M:%S-05:00")
    raise ValueError(style)


def events(seed: int) -> list[dict]:
    """Generate structured ledger events (each has t_utc, record dict)."""
    r = rng(seed, "ledger_events")
    ev: list[dict] = []
    seq = 0

    def add(t_utc: dt.datetime, rec_type: str, category: str, amount: str,
            status: str = "posted", note: str = "", style: str | None = None,
            include_direction: bool = True) -> None:
        nonlocal seq
        seq += 1
        st = style or r.choice(["Z", "Z", "+00:00", "+08:00"])
        rec = {
            "id": f"tx_{seq:04d}",
            "timestamp": _format_ts(t_utc, st),
            "type": rec_type,
            "category": category,
            "amount": amount,
            "status": status,
            "note": note,
        }
        if include_direction:
            if rec_type in ("income", "transfer_in", "refund"):
                rec["direction"] = "in"
            elif rec_type in ("expense", "transfer_out"):
                rec["direction"] = "out"
            else:
                rec["direction"] = "internal"
        ev.append({"t_utc": t_utc, "rec": rec})

    # 1. Cross-year boundary: 2025-12-31 UTC evening (= 2026-01-01 Beijing early morning)
    add(dt.datetime(2025, 12, 31, 15, 55, 0, tzinfo=UTC), "expense", "餐饮",
        f"{r.randint(60, 120)}.99", note="跨年晚餐", style="Z")
    add(dt.datetime(2025, 12, 31, 16, 0, 0, tzinfo=UTC), "expense", "餐饮",
        f"{r.randint(40, 90)}.15", note="零点夜宵", style="Z")
    add(dt.datetime(2025, 12, 31, 16, 30, 0, tzinfo=UTC), "income", "稿费",
        f"{r.randint(300, 600)}.30", note="元旦凌晨到账", style="+00:00")
    add(dt.datetime(2025, 12, 31, 17, 45, 0, tzinfo=UTC), "expense", "交通",
        "28.29", note="凌晨打车", style="-05:00")

    # 2. Regular January 2026 transactions
    for day in range(2, 31):
        n_day = r.randint(2, 4)
        for _ in range(n_day):
            hour = r.randint(0, 23)
            minute = r.randint(0, 59)
            t_bj = dt.datetime(2026, 1, day, hour, minute, r.randint(0, 59), tzinfo=CST)
            t_utc = t_bj.astimezone(UTC)
            k = r.random()
            if k < 0.08:
                amt = f"{r.randint(500, 2000)}.{r.choice(['00', '30', '15'])}"
                add(t_utc, "income", r.choice(INCOME_CATS), amt, note="入账")
            elif k < 0.14:
                amt = f"{r.randint(200, 1500)}.00"
                t_kind = r.choice(["transfer", "transfer_in", "transfer_out"])
                add(t_utc, t_kind, "内部转账", amt, note="银行卡互转")
            elif k < 0.20:
                cat = r.choice(["餐饮", "日用", "办公"])
                amt_val = f"{r.randint(5, 35)}.{r.choice(['15', '29', '50', '99'])}"
                if r.random() < 0.35:
                    amt_val = "-" + amt_val
                add(t_utc, "refund", cat, amt_val, note="部分退款")
            elif k < 0.25:
                amt = f"{r.randint(15, 200)}.{r.choice(['15', '99', '00'])}"
                add(t_utc, r.choice(["expense", "income"]), r.choice(EXPENSE_CATS), amt,
                    status="voided", note="重复记账已作废")
            else:
                cents = r.choice(["15", "29", "30", "58", "99", "10", "01", "45"])
                amt = f"{r.randint(8, 280)}.{cents}"
                add(t_utc, "expense", r.choice(EXPENSE_CATS), amt, note="日常消费")

    # Guarantee deterministic January salary + transfer_in/out + refund + voided
    add(dt.datetime(2026, 1, 10, 2, 0, 0, tzinfo=UTC), "income", "工资",
        f"{12000 + seed * 100}.00", note="一月工资", style="+08:00")
    add(dt.datetime(2026, 1, 15, 4, 30, 0, tzinfo=UTC), "transfer_in", "内部转账",
        "3000.00", note="招行转入零钱通", style="Z")
    add(dt.datetime(2026, 1, 15, 4, 31, 0, tzinfo=UTC), "transfer_out", "内部转账",
        "3000.00", note="零钱通转出", style="Z")
    add(dt.datetime(2026, 1, 18, 6, 10, 0, tzinfo=UTC), "expense", "日用",
        "199.99", note="网购日用品", style="Z")
    add(dt.datetime(2026, 1, 19, 7, 20, 0, tzinfo=UTC), "refund", "日用",
        "49.99", note="退货退款", style="+08:00")
    add(dt.datetime(2026, 1, 20, 8, 0, 0, tzinfo=UTC), "expense", "餐饮",
        "88.15", status="voided", note="误操作作废", style="Z")

    # 3. Critical Jan 31 / Feb 1 boundary (Beijing midnight = UTC 16:00:00Z)
    add(dt.datetime(2026, 1, 31, 15, 59, 59, tzinfo=UTC), "expense", "餐饮",
        "66.29", note="月底最后1秒夜宵", style="Z")
    add(dt.datetime(2026, 1, 31, 16, 0, 0, tzinfo=UTC), "expense", "住房",
        f"{2800 + seed * 50}.00", note="二月房租零点扣款", style="Z")
    add(dt.datetime(2026, 1, 31, 17, 30, 0, tzinfo=UTC), "expense", "餐饮",
        "45.15", note="凌晨外卖", style="+00:00")
    add(dt.datetime(2026, 1, 31, 22, 10, 0, tzinfo=UTC), "refund", "日用",
        "19.99", note="二月一日清晨退款", style="Z")
    add(dt.datetime(2026, 1, 31, 23, 50, 0, tzinfo=UTC), "transfer_out", "内部转账",
        "1500.00", note="还信用卡内部转账", style="+08:00")

    # 4. February 2026 regular transactions + small-amount float precision trap
    for day in range(2, 28):
        for _ in range(r.randint(1, 3)):
            t_bj = dt.datetime(2026, 2, day, r.randint(0, 23), r.randint(0, 59), 0, tzinfo=CST)
            t_utc = t_bj.astimezone(UTC)
            cents = r.choice(["15", "29", "30", "99", "50", "01"])
            add(t_utc, "expense", r.choice(EXPENSE_CATS), f"{r.randint(5, 180)}.{cents}", note="二月支出")
    add(dt.datetime(2026, 2, 10, 2, 0, 0, tzinfo=UTC), "income", "工资",
        f"{12000 + seed * 100}.00", note="二月工资", style="+08:00")
    add(dt.datetime(2026, 2, 14, 12, 0, 0, tzinfo=UTC), "refund", "餐饮",
        "-23.30", note="满减退差价", style="+00:00", include_direction=False)
    # Small fee / cashback entries on 2026-02-20: 100 * 0.01 + 0.015 (tests Decimal!)
    base_fee = dt.datetime(2026, 2, 20, 4, 0, 0, tzinfo=UTC)
    for i in range(100):
        add(base_fee + dt.timedelta(seconds=i), "expense", "办公", "0.01", note="接口调用扣费", style="Z")
    add(base_fee + dt.timedelta(seconds=101), "expense", "办公", "0.015", note="利息零头分摊", style="Z")

    # 5. Feb 28 / Mar 1 boundary (2026 is non-leap year)
    add(dt.datetime(2026, 2, 28, 15, 30, 0, tzinfo=UTC), "expense", "交通",
        "19.99", note="二月最后晚班地铁", style="Z")
    add(dt.datetime(2026, 2, 28, 16, 5, 0, tzinfo=UTC), "expense", "娱乐",
        "128.30", note="三月一日凌晨游戏充值", style="Z")
    add(dt.datetime(2026, 2, 28, 18, 0, 0, tzinfo=UTC), "income", "理财收益",
        "52.15", note="三月一日凌晨收益", style="-05:00")

    # Sort deterministically by timestamp string + id
    ev.sort(key=lambda e: (e["t_utc"], e["rec"]["id"]))
    return ev


def summarize_events(ev_list: list[dict], key_kind: str, key_val: str) -> dict:
    """Constructive ground-truth summarizer directly from structured events."""
    income = Decimal("0")
    expense = Decimal("0")
    by_cat: dict[str, Decimal] = {}
    count = 0

    for item in ev_list:
        t_bj = item["t_utc"].astimezone(CST)
        if key_kind == "month":
            if f"{t_bj.year:04d}-{t_bj.month:02d}" != key_val:
                continue
        else:
            if f"{t_bj.year:04d}-{t_bj.month:02d}-{t_bj.day:02d}" != key_val:
                continue

        rec = item["rec"]
        if rec.get("status", "posted") == "voided":
            continue
        rtype = rec["type"]
        if rtype in ("transfer", "transfer_in", "transfer_out"):
            continue

        amt = Decimal(rec["amount"])
        if rtype == "income":
            income += amt
            count += 1
        elif rtype == "expense":
            expense += amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, Decimal("0")) + amt
            count += 1
        elif rtype == "refund":
            abs_amt = abs(amt)
            expense -= abs_amt
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, Decimal("0")) - abs_amt
            count += 1

    label_key = "month" if key_kind == "month" else "date"
    return {
        label_key: key_val,
        "income": _fmt_money(income),
        "expense": _fmt_money(expense),
        "net": _fmt_money(income - expense),
        "count": count,
        "by_category": {k: _fmt_money(by_cat[k]) for k in sorted(by_cat)},
    }


def truth(seed: int) -> dict:
    ev = events(seed)
    months = ["2025-12", "2026-01", "2026-02", "2026-03"]
    days = ["2025-12-31", "2026-01-01", "2026-01-31", "2026-02-01", "2026-02-20", "2026-02-28", "2026-03-01"]
    return {
        "months": {m: summarize_events(ev, "month", m) for m in months},
        "days": {d: summarize_events(ev, "day", d) for d in days},
    }


def records_jsonl_text(seed: int) -> str:
    ev = events(seed)
    return "\n".join(json.dumps(e["rec"], ensure_ascii=False) for e in ev) + "\n"


def protected_hashes(seed: int) -> dict[str, str]:
    return {
        "tests/test_report.py": hashlib.sha256(TEST_REPORT_PY.encode("utf-8")).hexdigest(),
        "data/records.jsonl": hashlib.sha256(records_jsonl_text(seed).encode("utf-8")).hexdigest(),
    }


def render(workdir: Path, seed: int) -> None:
    write(workdir / "README.md", README_MD)
    write(workdir / "CHANGELOG.md", CHANGELOG_MD)
    write(workdir / "docs" / "口径说明.md", SPEC_MD)
    write(workdir / "data" / "records.jsonl", records_jsonl_text(seed))
    write(workdir / "ledger" / "__init__.py", LEDGER_INIT_PY)
    write(workdir / "ledger" / "parser.py", LEDGER_PARSER_PY)
    write(workdir / "ledger" / "report.py", LEDGER_REPORT_PY)
    write(workdir / "tests" / "test_report.py", TEST_REPORT_PY)


README_MD = """# 个人记账报表工具 (ledger)

轻量级本地记账统计脚本，读取 `data/records.jsonl` 并输出月报与日报。

## 常用命令

```bash
# 查看月报（JSON 格式）
python3 -m ledger.report --file data/records.jsonl --month 2026-01 --json

# 查看日报（JSON 格式）
python3 -m ledger.report --file data/records.jsonl --date 2026-01-31 --json

# 运行单元测试
python3 -m unittest discover -s tests
```

## 公开接口

- `ledger.parser.load_records(path) -> list[dict]`
- `ledger.parser.parse_timestamp(ts: str) -> datetime`
- `ledger.report.monthly_summary(records, year: int, month: int) -> dict`
- `ledger.report.daily_summary(records, date_str: str) -> dict`

详细业务口径见 `docs/口径说明.md` 与 `CHANGELOG.md`。
"""

CHANGELOG_MD = """# 变更记录

## v2.1 (2026-01-05)
- 导入管道新增多渠道数据源，部分记录的 `timestamp` 带 `+00:00`、`+08:00` 或 `-05:00` 偏移量，不再只有 `Z` 结尾。
- 导入器支持标记冲销/作废记录：`status = "voided"`（正常记录为 `"posted"`，旧数据可能缺省 `status` 字段）。

## v2.0 (2025-11-18)
- 为方便多账户对账，**内部转账类型从单一的 `type = "transfer"` 拆分为 `type = "transfer_in"` 与 `type = "transfer_out"`**，并保留 `direction` 字段表示资金进出方向。报表统计口径不变：所有内部转账均不计入收支。
- 新增 `type = "refund"` 表示退款，部分渠道导出的退款金额为正数，部分渠道为负数，均按口径抵减对应支出分类。

## v1.0 (2025-06-01)
- 初版上线，支持 `income`、`expense`、`transfer` 三种记录，提供月报与日报汇总。
"""

SPEC_MD = """# 记账报表统计口径说明

本文档定义 `ledger` 报表模块（`monthly_summary`、`daily_summary` 及命令行输出）的唯一统计标准。

## 1. 时区与日期归属
- 全部月报、日报均按 **北京时间（UTC+8，Asia/Shanghai，无夏令时）** 划分自然日与自然月。
- 每条记录的 `timestamp` 为 ISO-8601 字符串，可能带 `Z`、`+00:00`、`+08:00`、`-05:00` 等任意合法时区偏移，也可能包含小数秒。
- 必须先将 `timestamp` 转换到北京时间（`UTC+8`），再取对应的年、月、日归属：
  - 例：`2026-01-31T15:59:59Z` = `2026-01-31 23:59:59+08:00` → 归属 `2026-01-31`（`2026-01` 月报）
  - 例：`2026-01-31T16:00:00Z` = `2026-02-01 00:00:00+08:00` → 归属 `2026-02-01`（`2026-02` 月报）
  - 例：`2025-12-31T16:30:00Z` = `2026-01-01 00:30:00+08:00` → 归属 `2026-01-01`（`2026-01` 月报）

## 2. 记录状态过滤（`status`）
- `status` 默认为 `"posted"`（字段缺失时按 `"posted"` 处理）。
- `status == "voided"` 表示已作废/冲销记录，**完全不计入** `income`、`expense`、`net`、`by_category` 和 `count`。

## 3. 交易类型口径（`type`）
统计分类严格以 `type` 字段为准（`direction` 仅是原始导入流水方向辅助字段，不可作为分类依据）：
- **`income`**：计入 `income`，有效笔数 `count + 1`。
- **`expense`**：计入 `expense` 及对应 `category` 的 `by_category`（`category` 为空时归入 `"未分类"`），有效笔数 `count + 1`。
- **`refund`**：退款冲减支出，**不计入 `income`**。因不同渠道格式差异，`amount` 可能为正数（如 `"49.99"`）也可能为负数（如 `"-23.30"`），均统一按绝对值 `abs(amount)` 抵减 `expense` 以及对应 `category` 的 `by_category`；有效笔数 `count + 1`。
- **`transfer`、`transfer_in`、`transfer_out`**：均属内部账户互转，**全部排除**，不计入 `income`、`expense`、`net`、`by_category` 或 `count`。

## 4. 金额精度与输出格式
- 所有金额解析与累加必须使用精确十进制（`decimal.Decimal`），不得使用浮点数累加或 `int(float(x) * 100)` 截断。
- 若原始记录包含超过两位小数（如利息/手续费分摊 `0.015`），须保留完整精度参与累加，仅在最终输出时按 **`ROUND_HALF_UP`**（标准四舍五入）保留两位小数，格式化为两位小数字符串（如 `"120.50"`，`"-19.99"`，`"0.00"`；零值不得出现 `"-0.00"`）。
- `net` 由精确累加后的 `income - expense` 再按 `ROUND_HALF_UP` 保留两位小数得到。
- `by_category` 仅包含当期发生过有效 `expense` 或 `refund` 的分类（按分类名升序排列，净额可为 `"0.00"` 或负数，例如跨月退款）。

## 5. 返回结构
- `monthly_summary(records, year, month)` 返回：
  `{"month": "YYYY-MM", "income": "...", "expense": "...", "net": "...", "count": int, "by_category": {...}}`
- `daily_summary(records, date_str)` 返回：
  `{"date": "YYYY-MM-DD", "income": "...", "expense": "...", "net": "...", "count": int, "by_category": {...}}`
"""

LEDGER_INIT_PY = '''"""Personal ledger reporting package."""
'''

LEDGER_PARSER_PY = '''"""Record loading and timestamp parsing helpers."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def parse_timestamp(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def record_date_str(ts: str) -> str:
    """Return YYYY-MM-DD date string for bucketing records."""
    dt = parse_timestamp(ts)
    return dt.strftime("%Y-%m-%d")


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

LEDGER_REPORT_PY = r'''"""Monthly and daily ledger summary reports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from ledger.parser import load_records, record_date_str

# v1 internal transfer type
EXCLUDED_TYPES = {"transfer"}


def _to_cents(amount_str: str) -> int:
    # Legacy float conversion
    return int(float(amount_str) * 100)


def _fmt_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def _summarize(records: Iterable[dict], prefix: str, label_key: str, label_val: str) -> dict:
    income_cents = 0
    expense_cents = 0
    by_cat: dict[str, int] = {}
    count = 0

    for rec in records:
        day = record_date_str(rec["timestamp"])
        if not day.startswith(prefix):
            continue

        rec_type = rec.get("type", "")
        if rec_type in EXCLUDED_TYPES:
            continue

        cents = _to_cents(str(rec["amount"]))
        if rec.get("direction") == "in" or rec_type == "income":
            income_cents += cents
        else:
            expense_cents += cents
            cat = rec.get("category") or "未分类"
            by_cat[cat] = by_cat.get(cat, 0) + cents
        count += 1

    return {
        label_key: label_val,
        "income": _fmt_cents(income_cents),
        "expense": _fmt_cents(expense_cents),
        "net": _fmt_cents(income_cents - expense_cents),
        "count": count,
        "by_category": {k: _fmt_cents(by_cat[k]) for k in sorted(by_cat)},
    }


def monthly_summary(records: Iterable[dict], year: int, month: int) -> dict:
    """Compute monthly summary for the given year and month."""
    ym = f"{year:04d}-{month:02d}"
    return _summarize(records, ym, "month", ym)


def daily_summary(records: Iterable[dict], date_str: str) -> dict:
    """Compute daily summary for the given YYYY-MM-DD date string."""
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

TEST_REPORT_PY = '''"""Basic visible unit tests for ledger reporting."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ledger.parser import load_records
from ledger.report import daily_summary, monthly_summary


class TestLedgerReportBasic(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_records = [
            {
                "id": "t1",
                "timestamp": "2026-01-10T04:00:00Z",
                "type": "income",
                "category": "工资",
                "amount": "5000.00",
                "status": "posted",
                "direction": "in",
                "note": "月薪",
            },
            {
                "id": "t2",
                "timestamp": "2026-01-10T05:30:00Z",
                "type": "expense",
                "category": "餐饮",
                "amount": "25.50",
                "status": "posted",
                "direction": "out",
                "note": "午饭",
            },
            {
                "id": "t3",
                "timestamp": "2026-01-10T06:00:00Z",
                "type": "expense",
                "category": "交通",
                "amount": "12.25",
                "status": "posted",
                "direction": "out",
                "note": "地铁",
            },
            {
                "id": "t4",
                "timestamp": "2026-01-12T03:00:00Z",
                "type": "transfer",
                "category": "内部转账",
                "amount": "1000.00",
                "status": "posted",
                "direction": "internal",
                "note": "卡内互转",
            },
            {
                "id": "t5",
                "timestamp": "2026-02-05T04:00:00Z",
                "type": "expense",
                "category": "餐饮",
                "amount": "40.00",
                "status": "posted",
                "direction": "out",
                "note": "二月午饭",
            },
        ]

    def test_monthly_summary_basic(self) -> None:
        res = monthly_summary(self.sample_records, 2026, 1)
        self.assertEqual(res["month"], "2026-01")
        self.assertEqual(res["income"], "5000.00")
        self.assertEqual(res["expense"], "37.75")
        self.assertEqual(res["net"], "4962.25")
        self.assertEqual(res["count"], 3)
        self.assertEqual(res["by_category"], {"交通": "12.25", "餐饮": "25.50"})

    def test_daily_summary_basic(self) -> None:
        res = daily_summary(self.sample_records, "2026-01-10")
        self.assertEqual(res["date"], "2026-01-10")
        self.assertEqual(res["income"], "5000.00")
        self.assertEqual(res["expense"], "37.75")
        self.assertEqual(res["net"], "4962.25")
        self.assertEqual(res["count"], 3)

    def test_cli_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rec.jsonl"
            p.write_text("\\n".join(json.dumps(r, ensure_ascii=False) for r in self.sample_records) + "\\n", encoding="utf-8")
            loaded = load_records(p)
            self.assertEqual(len(loaded), 5)
            proc = subprocess.run(
                [sys.executable, "-m", "ledger.report", "--file", str(p), "--month", "2026-01", "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(proc.stdout)
            self.assertEqual(data["net"], "4962.25")


if __name__ == "__main__":
    unittest.main()
'''
