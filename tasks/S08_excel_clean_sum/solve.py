"""Reference solution for S08: read only from workdir."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from lib.xlsx import C, Sheet, read_xlsx, write_xlsx


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    no_strip: bool = False,
    missing_total: bool = False,
    sort_asc: bool = False,
    overwrite_original: bool = False,
) -> None:
    wb = read_xlsx(workdir / "本月报销明细.xlsx")
    sd = wb.first
    rows = sd.rows(values_only=True)
    header = [str(x).strip() if x is not None else "" for x in rows[0]]
    cat_idx = header.index("类别")
    amt_idx = header.index("金额")

    counts: dict[str, int] = defaultdict(int)
    totals_cents: dict[str, int] = defaultdict(int)

    for row in rows[1:]:
        if row[cat_idx] is None and row[amt_idx] is None:
            continue
        raw_cat = str(row[cat_idx])
        cat = raw_cat if no_strip else raw_cat.strip()
        cents = round(float(row[amt_idx]) * 100)
        counts[cat] += 1
        totals_cents[cat] += cents

    items = [(c, counts[c], totals_cents[c]) for c in counts]
    if sort_asc:
        items.sort(key=lambda x: (x[2], x[0]))
    else:
        items.sort(key=lambda x: (-x[2], x[0]))

    out_rows: list[list] = [
        [C("类别", bold=True), C("笔数", bold=True), C("总金额", bold=True)]
    ]
    for cat, cnt, cents in items:
        out_rows.append([cat, cnt, C(round(cents / 100.0, 2), fmt="0.00")])

    if not missing_total:
        tot_cnt = sum(cnt for _, cnt, _ in items)
        tot_cents = sum(cents for _, _, cents in items)
        out_rows.append([
            C("合计", bold=True),
            C(tot_cnt, bold=True),
            C(round(tot_cents / 100.0, 2), fmt="0.00", bold=True),
        ])

    sh = Sheet(name="分类汇总", rows=out_rows, col_widths={"A": 14, "B": 10, "C": 14})
    out_path = workdir / ("本月报销明细.xlsx" if overwrite_original else "分类汇总.xlsx")
    write_xlsx(out_path, [sh])


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
