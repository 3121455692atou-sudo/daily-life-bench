import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text
from lib.formulas import cell_number, read_submission


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c05_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _txt(v) -> str:
    return "" if v is None else re.sub(r"\s+", "", norm_text(str(v)))


def _pick_summary_sheet(wb):
    if "销售汇总" in wb.sheets:
        return wb["销售汇总"]
    visible = [wb[n] for n in wb.order if wb[n].state == "visible"]
    for sd in visible:
        if "汇总" in norm_text(sd.name):
            return sd
    if len(visible) == 1:
        return visible[0]
    return None


def check(workdir: Path, seed: int) -> dict:
    res = Result("C05")
    t = truth(seed)

    # Fatal check: original inputs must not be modified or deleted
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched}")

    f = find_file(workdir, "汇总.xlsx")
    if not res.add("file", f is not None, "没有 汇总.xlsx"):
        return res.to_dict()

    try:
        wb = read_submission(f)
    except Exception as e:  # noqa: BLE001
        res.add("readable", False, f"汇总.xlsx 无法读取：{e}")
        return res.to_dict()

    sd = _pick_summary_sheet(wb)
    if not res.add("sheet", sd is not None, f"找不到 销售汇总 表，现有工作表：{wb.order}"):
        return res.to_dict()

    # Locate header row
    hdr_row = None
    col_map = None
    want_months = [f"{m}月" for m in t["months"]]
    for r in range(1, min(sd.max_row, 8) + 1):
        vals = [_txt(sd.cells[(r, c)].value) if (r, c) in sd.cells else "" for c in range(1, sd.max_col + 1)]
        if not vals:
            continue
        # Expect exact order: 大区, 1月, 2月, 3月, 4月, 5月, 6月, 合计
        for start_c in range(len(vals)):
            sub = vals[start_c : start_c + 8]
            if len(sub) < 8:
                break
            reg_ok = any(k in sub[0] for k in ("大区", "区域"))
            months_ok = all(want_months[i] in sub[1 + i] for i in range(6))
            tot_ok = any(k in sub[7] for k in ("合计", "总计"))
            if reg_ok and months_ok and tot_ok:
                hdr_row = r
                col_map = list(range(start_c + 1, start_c + 9))
                break
        if hdr_row is not None:
            break

    if not res.add("header", hdr_row is not None, "表头行缺失或列顺序不符合 [大区, 1月..6月, 合计]"):
        return res.to_dict()

    # Collect non-empty rows below header
    data_rows = []
    for r in range(hdr_row + 1, sd.max_row + 1):
        lab = _txt(sd.cells[(r, col_map[0])].value) if (r, col_map[0]) in sd.cells else ""
        if lab:
            data_rows.append((r, lab))

    want_labels = list(t["regions"]) + ["合计"]
    got_labels = [lab for _, lab in data_rows]
    # Allow "总计" for final row label
    norm_got = ["合计" if (i == len(got_labels) - 1 and x in ("合计", "总计")) else x for i, x in enumerate(got_labels)]
    if not res.add("row_labels", norm_got == want_labels, f"行标签或顺序不对：got {got_labels!r} vs want {want_labels!r}"):
        return res.to_dict()

    tol = 0.005
    month_bad = []
    row_tot_bad = []
    for idx, reg in enumerate(t["regions"]):
        r_num = data_rows[idx][0]
        for mi, m in enumerate(t["months"]):
            got = cell_number(sd, r_num, col_map[1 + mi])
            want = t["totals"][reg][m] / 100.0
            if got is None or abs(got - want) > tol:
                month_bad.append((reg, f"{m}月", got, round(want, 2)))
        got_rt = cell_number(sd, r_num, col_map[7])
        want_rt = t["row_totals"][reg] / 100.0
        if got_rt is None or abs(got_rt - want_rt) > tol:
            row_tot_bad.append((reg, got_rt, round(want_rt, 2)))

    tot_r = data_rows[-1][0]
    col_tot_bad = []
    for mi, m in enumerate(t["months"]):
        got = cell_number(sd, tot_r, col_map[1 + mi])
        want = t["col_totals"][m] / 100.0
        if got is None or abs(got - want) > tol:
            col_tot_bad.append((f"{m}月", got, round(want, 2)))
    got_grand = cell_number(sd, tot_r, col_map[7])
    want_grand = t["grand_total"] / 100.0
    if got_grand is None or abs(got_grand - want_grand) > tol:
        col_tot_bad.append(("总计", got_grand, round(want_grand, 2)))

    res.add("month_values", not month_bad, f"大区月度金额不对：{month_bad[:5]}")
    res.add("row_totals", not row_tot_bad, f"大区合计列不对：{row_tot_bad[:5]}")
    res.add("col_totals", not col_tot_bad, f"底部合计行不对：{col_tot_bad[:5]}")

    return res.to_dict()
