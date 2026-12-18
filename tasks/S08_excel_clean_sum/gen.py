"""Generator for S08: monthly expense sheet clean & summarize by category."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path

from lib.common import rng
from lib.xlsx import C, Sheet, write_xlsx

STAFF = [
    "陈思远", "林知夏", "周明轩", "许嘉宁", "沈清河",
    "顾安然", "陆子墨", "宋婉清", "程宇航", "何书瑶",
]

CAT_ITEMS: dict[str, tuple[list[str], tuple[int, int]]] = {
    "差旅": (
        ["高铁票（往返杭州）", "出差酒店住宿费", "出差机票改签费", "客户驻场住宿", "城际高铁二等座"],
        (260, 1850),
    ),
    "餐饮": (
        ["客户午餐招待", "加班工作餐", "团队项目复盘餐", "客户商务晚宴", "外勤误餐补贴"],
        (45, 580),
    ),
    "办公用品": (
        ["A4打印纸与文件夹", "白板笔与便签纸", "人体工学鼠标垫", "打印机硒鼓耗材", "装订机及订书钉"],
        (35, 420),
    ),
    "交通": (
        ["拜访客户网约车", "机场快轨与打车", "加班夜间打车费", "市内地铁交通卡", "展会往返出租车"],
        (18, 165),
    ),
    "通讯": (
        ["业务手机月租费", "国际漫游流量包", "客服热线充值费", "外勤流量套餐费", "对公话费月结"],
        (50, 290),
    ),
    "快递": (
        ["寄送合同顺丰快递", "样品同城闪送费", "发票邮寄快递费", "展会物料寄运", "设备返修快递费"],
        (15, 140),
    ),
}


def _build_data(seed: int) -> tuple[list[tuple[dt.date, str, str, str, int]], list[tuple[str, int, int]]]:
    r = rng(seed, "s08_data")
    year = 2026
    month = r.randint(1, 11)
    n_rows = r.randint(28, 38)

    cats = ["差旅", "餐饮", "办公用品", "交通", "通讯"]
    if r.random() < 0.55:
        cats.append("快递")

    # Guarantee every category appears at least 3 times
    chosen_cats = list(cats) * 3
    while len(chosen_cats) < n_rows:
        chosen_cats.append(r.choice(cats))
    r.shuffle(chosen_cats)

    records: list[list] = []
    for i, cat in enumerate(chosen_cats):
        day = r.randint(1, 28)
        d = dt.date(year, month, day)
        person = r.choice(STAFF)
        items, (lo, hi) = CAT_ITEMS[cat]
        reason = r.choice(items)
        cents = r.randint(lo, hi) * 100 + r.choice([0, 0, 20, 40, 50, 60, 80, 95])
        records.append([d, person, cat, reason, cents])

    # Ensure strictly distinct category total amounts so ordering has zero locale/collation ambiguity
    while True:
        sums: dict[str, int] = defaultdict(int)
        for rec in records:
            sums[rec[2]] += rec[4]
        if len(set(sums.values())) == len(sums):
            break
        # Nudge one record of a colliding category
        seen_vals: set[int] = set()
        for c_name, val in sums.items():
            if val in seen_vals:
                for rec in records:
                    if rec[2] == c_name:
                        rec[4] += 137
                        break
                break
            seen_vals.add(val)

    # Sort chronologically by date for realism
    records.sort(key=lambda x: (x[0], x[1], x[2]))

    # Inject leading/trailing spaces into 5-8 rows across >= 3 distinct categories
    dirty_cats = r.sample(cats, k=min(len(cats), r.randint(3, 4)))
    dirty_indices: list[int] = []
    for dc in dirty_cats:
        cand = [idx for idx, rec in enumerate(records) if rec[2] == dc]
        pick = r.sample(cand, k=min(len(cand) - 1, r.randint(1, 2)))
        dirty_indices.extend(pick)

    dirty_set = set(dirty_indices)
    rendered_rows: list[tuple[dt.date, str, str, str, int]] = []
    for idx, (d, person, cat, reason, cents) in enumerate(records):
        disp_cat = cat
        if idx in dirty_set:
            variant = r.choice(["trail", "lead", "both"])
            if variant == "trail":
                disp_cat = cat + " "
            elif variant == "lead":
                disp_cat = " " + cat
            else:
                disp_cat = " " + cat + " "
        rendered_rows.append((d, person, disp_cat, reason, cents))

    # Constructive ground truth from clean categories
    counts: dict[str, int] = defaultdict(int)
    totals: dict[str, int] = defaultdict(int)
    for _, _, raw_cat, _, cents in rendered_rows:
        c = raw_cat.strip()
        counts[c] += 1
        totals[c] += cents

    summary = sorted(
        [(c, counts[c], totals[c]) for c in counts],
        key=lambda x: (-x[2], x[0]),
    )
    return rendered_rows, summary


def render(workdir: Path, seed: int) -> None:
    rows, _ = _build_data(seed)
    sheet_rows: list[list] = [
        [C("日期", bold=True), C("报销人", bold=True), C("类别", bold=True), C("事由", bold=True), C("金额", bold=True)]
    ]
    for d, person, disp_cat, reason, cents in rows:
        sheet_rows.append([
            C(d, fmt="yyyy-mm-dd"),
            person,
            disp_cat,
            reason,
            C(round(cents / 100.0, 2), fmt="0.00"),
        ])
    sh = Sheet(
        name="报销明细",
        rows=sheet_rows,
        col_widths={"A": 13, "B": 11, "C": 13, "D": 24, "E": 12},
    )
    write_xlsx(workdir / "本月报销明细.xlsx", [sh])


def truth(seed: int) -> dict:
    _, summary = _build_data(seed)
    total_cnt = sum(c for _, c, _ in summary)
    total_cents = sum(a for _, _, a in summary)
    return {
        "summary": summary,  # list of (cat, count, total_cents)
        "total_count": total_cnt,
        "total_cents": total_cents,
    }
