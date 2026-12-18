"""Checker for S08: excel_clean_sum."""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text
from lib.formulas import cell_number, read_submission


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_s08_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _txt(v) -> str:
    return "" if v is None else re.sub(r"\s+", "", norm_text(str(v)))


def _pick_sheet(wb):
    visible = [wb[n] for n in wb.order if wb[n].state == "visible"]
    for sd in visible:
        if "汇总" in norm_text(sd.name):
            return sd
    return visible[0] if visible else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("S08")
    t = truth(seed)

    # Fatal check: original xlsx must remain untouched
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原文件被改动或删除：{touched}")

    f = find_file(workdir, "分类汇总.xlsx")
    if not res.add("file", f is not None, "找不到 分类汇总.xlsx"):
        return res.to_dict()

    try:
        wb = read_submission(f)
    except Exception as e:
        res.add("readable", False, f"分类汇总.xlsx 无法读取：{e}")
        return res.to_dict()

    sd = _pick_sheet(wb)
    if not res.add("sheet", sd is not None, f"找不到可见工作表：{wb.order}"):
        return res.to_dict()

    # Locate header row: 类别, 笔数, 总金额
    hdr_row = None
    col_map = None
    for r in range(1, min(sd.max_row, 6) + 1):
        vals = [_txt(sd.cells[(r, c)].value) if (r, c) in sd.cells else "" for c in range(1, sd.max_col + 1)]
        for start_c in range(len(vals)):
            sub = vals[start_c : start_c + 3]
            if len(sub) < 3:
                break
            c0 = sub[0] in ("类别", "分类", "报销类别")
            c1 = sub[1] in ("笔数", "报销笔数", "数量", "条数")
            c2 = sub[2] in ("总金额", "金额", "合计金额", "报销总金额")
            if c0 and c1 and c2:
                hdr_row = r
                col_map = [start_c + 1, start_c + 2, start_c + 3]
                break
        if hdr_row is not None:
            break

    if not res.add("header", hdr_row is not None, "表头缺失或不符合 [类别, 笔数, 总金额]"):
        return res.to_dict()

    # Read data rows below header
    data_rows: list[tuple[int, str]] = []
    for r in range(hdr_row + 1, sd.max_row + 1):
        raw_v = sd.cells[(r, col_map[0])].value if (r, col_map[0]) in sd.cells else None
        raw_s = "" if raw_v is None else str(raw_v)
        if raw_s.strip():
            data_rows.append((r, raw_s))

    want_cats = [c for c, _, _ in t["summary"]]
    got_labels = [lab for _, lab in data_rows]
    totals = [i for i, lab in enumerate(got_labels) if _txt(lab) in ("合计", "总计")]
    has_total = totals == [len(got_labels) - 1]
    res.add("has_total_row", has_total, f"末尾缺少 合计 行，现有行标签：{got_labels!r}")

    # Also ensure category labels have no leading/trailing spaces left or duplicate category rows
    cat_labels_raw = got_labels[:-1] if has_total else got_labels
    cat_labels_norm = [norm_text(x) for x in cat_labels_raw]
    no_dup_cats = len(cat_labels_norm) == len(set(cat_labels_norm))
    res.add(
        "clean_categories",
        no_dup_cats and all(x == x.strip() for x in cat_labels_raw),
        f"存在重复或未去空格的类别：{cat_labels_raw!r}",
    )

    # The total is an independent rubric item, including for split categories.
    got_tot_cnt = got_tot_amt = None
    if has_total:
        tot_r = data_rows[-1][0]
        got_tot_cnt = cell_number(sd, tot_r, col_map[1])
        got_tot_amt = cell_number(sd, tot_r, col_map[2])
    want_tot_amt = t["total_cents"] / 100.0
    res.add(
        "total_values",
        got_tot_cnt is not None
        and abs(got_tot_cnt - t["total_count"]) <= 1e-6
        and got_tot_amt is not None
        and abs(got_tot_amt - want_tot_amt) <= 0.005,
        f"合计行数值不对：got=({got_tot_cnt}, {got_tot_amt}) vs want=({t['total_count']}, {want_tot_amt:.2f})",
    )

    if not res.add("row_order", cat_labels_norm == want_cats, f"类别列表或排序不对：got {cat_labels_raw!r} vs want {want_cats!r}"):
        return res.to_dict()

    bad_counts = []
    bad_amounts = []
    for idx, (cat, want_cnt, want_cents) in enumerate(t["summary"]):
        r_num = data_rows[idx][0]
        got_cnt = cell_number(sd, r_num, col_map[1])
        got_amt = cell_number(sd, r_num, col_map[2])
        if got_cnt is None or abs(got_cnt - want_cnt) > 1e-6:
            bad_counts.append((cat, got_cnt, want_cnt))
        want_amt = want_cents / 100.0
        if got_amt is None or abs(got_amt - want_amt) > 0.005:
            bad_amounts.append((cat, got_amt, round(want_amt, 2)))

    res.add("category_counts", not bad_counts, f"类别笔数不对：{bad_counts[:5]}")
    res.add("category_amounts", not bad_amounts, f"类别总金额不对：{bad_amounts[:5]}")

    return res.to_dict()
