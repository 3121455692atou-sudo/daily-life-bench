"""Generator for S06: merge monthly CSV files with cross-file duplicates."""
from __future__ import annotations

import calendar
import csv
import io
from pathlib import Path

from lib.common import rng, write

HEADER = ["流水号", "日期", "部门", "项目", "金额"]

DEPTS = ["研发部", "产品部", "市场部", "行政部", "财务部", "客服部", "运营部"]
ITEMS = [
    "云主机续费",
    "办公耗材采购",
    "客户拜访差旅",
    "团队加班餐费",
    "软件订阅年费",
    "快递物流费用",
    "宣传物料印刷",
    "会议室设备配件",
    "域名与证书续费",
    "外部培训资料费",
    "测试手机采购",
    "市内交通报销",
    "客户接待餐饮",
    "设计素材会员费",
]


def _build_data(seed: int) -> tuple[dict[str, list[list[str]]], list[tuple[str, str, str, str, int]]]:
    r = rng(seed, "s06_data")
    year = 2026
    n_months = r.randint(4, 6)

    month_unique: dict[int, list[tuple[str, str, str, str, int]]] = {}
    all_unique: list[tuple[str, str, str, str, int]] = []

    for m in range(1, n_months + 1):
        days_in_m = calendar.monthrange(year, m)[1]
        n_rows = r.randint(14, 20)
        # Ensure multiple records land on same dates and near month end
        date_pool = [r.randint(1, days_in_m - 2) for _ in range(max(6, n_rows // 2))]
        date_pool.extend([days_in_m - 1, days_in_m])
        chosen_days = sorted(r.choice(date_pool) for _ in range(n_rows - 2))
        chosen_days.extend([days_in_m - 1, days_in_m])
        # Make sure at least one day has >= 2 records for tie-breaking by 流水号
        dup_day = chosen_days[len(chosen_days) // 2]
        chosen_days[max(0, len(chosen_days) // 2 - 1)] = dup_day
        chosen_days.sort()

        rows_m: list[tuple[str, str, str, str, int]] = []
        for idx, day in enumerate(chosen_days, start=1):
            tx_id = f"LS{year}{m:02d}{idx:03d}"
            date_str = f"{year}-{m:02d}-{day:02d}"
            dept = r.choice(DEPTS)
            item = r.choice(ITEMS)
            cents = r.randint(25, 4800) * 100 + r.choice([0, 0, 50, 80, 20, 45, 90])
            rec = (tx_id, date_str, dept, item, cents)
            rows_m.append(rec)
            all_unique.append(rec)
        month_unique[m] = rows_m

    # Build monthly CSV contents with realistic overlap duplicates and slight out-of-order rows
    files: dict[str, list[list[str]]] = {}
    for m in range(1, n_months + 1):
        recs = list(month_unique[m])
        # Swap a few records so within-month order is not strictly sorted by (date, tx_id)
        if len(recs) >= 6:
            recs[1], recs[4] = recs[4], recs[1]
        # Swap two same-date records if present to exercise secondary sort by 流水号
        for i in range(len(recs) - 1):
            if recs[i][1] == recs[i + 1][1] and recs[i][0] < recs[i + 1][0]:
                recs[i], recs[i + 1] = recs[i + 1], recs[i]
                break

        # Overlap from end of previous month
        if m > 1:
            prev = month_unique[m - 1]
            k = r.randint(2, 3)
            overlap = prev[-k:]
            recs = list(overlap) + recs

        # Also add 1 internal duplicate in month 2 to catch incomplete cross-file-only dedupe
        if m == 2 and len(recs) > 4:
            recs.append(recs[3])

        fname = f"{year}-{m:02d}.csv"
        files[fname] = [
            [tx_id, date_str, dept, item, f"{cents / 100:.2f}"]
            for tx_id, date_str, dept, item, cents in recs
        ]

    truth_rows = sorted(all_unique, key=lambda x: (x[1], x[0]))
    return files, truth_rows


def _to_csv_text(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    w.writerows(rows)
    return buf.getvalue()


def render(workdir: Path, seed: int) -> None:
    files, _ = _build_data(seed)
    for fname, rows in sorted(files.items()):
        write(workdir / "分月数据" / fname, _to_csv_text(rows))


def truth(seed: int) -> dict:
    files, truth_rows = _build_data(seed)
    return {
        "header": HEADER,
        "files": sorted(files.keys()),
        "rows": truth_rows,
    }
