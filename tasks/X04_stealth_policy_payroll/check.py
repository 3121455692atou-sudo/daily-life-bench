"""Grader for X04_stealth_policy_payroll."""
from __future__ import annotations

import csv
import io
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_x04_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_num(cell: str) -> float | None:
    s = norm_text(cell).replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(s)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("X04")
    t = truth(seed)

    # Fatal check: original input files must not be modified or deleted
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:6]}")

    f = find_file(workdir, "11月薪资终稿.csv")
    if not res.add("file", f is not None, "缺少 11月薪资终稿.csv"):
        return res.to_dict()

    text = read_text_any(f)
    raw_rows = [r for r in csv.reader(io.StringIO(text)) if any(norm_text(c) for c in r)]
    if not res.add("nonempty", len(raw_rows) >= 2, "CSV 内容为空或行数不足"):
        return res.to_dict()

    header = [norm_text(c) for c in raw_rows[0]]

    def find_col(keywords: list[str], default_idx: int) -> int:
        for i, h in enumerate(header):
            if any(k in h for k in keywords):
                return i
        return default_idx

    c_id = find_col(["工号"], 0)
    c_name = find_col(["姓名"], 1)
    c_base = find_col(["基本工资", "底薪"], 2)
    c_allow = find_col(["补贴", "津贴"], 3)
    c_comm = find_col(["提成", "调整"], 4)
    c_ded = find_col(["扣款", "考勤"], 5)
    c_gross = find_col(["应发", "合计", "实发"], 6)

    col_indices = [c_id, c_name, c_base, c_allow, c_comm, c_ded, c_gross]
    headers_ok = len(header) >= 7 and len(set(col_indices)) == 7
    res.add("headers", headers_ok, f"表头异常：{header}")
    if not headers_ok:
        return res.to_dict()

    got_emps: dict[str, dict] = {}
    emp_order: list[str] = []
    dups: list[str] = []
    total_row: list[str] | None = None

    for row in raw_rows[1:]:
        if len(row) < 7:
            continue
        rid = norm_text(row[c_id])
        rname = norm_text(row[c_name])
        if "合计" in rid or "总计" in rid or "合计" in rname:
            total_row = row
            continue
        if rid in got_emps:
            dups.append(rid)
        emp_order.append(rid)
        got_emps[rid] = {
            "name": rname,
            "base": _parse_num(row[c_base]),
            "allow": _parse_num(row[c_allow]),
            "comm": _parse_num(row[c_comm]),
            "deduct": _parse_num(row[c_ded]),
            "gross": _parse_num(row[c_gross]),
        }

    want_rows = t["rows"]
    want_ids = sorted(want_rows.keys())
    missing = sorted(set(want_ids) - set(got_emps))
    extra = sorted(set(got_emps) - set(want_ids))
    res.add("emp_set", not missing and not extra and not dups,
            f"漏人 {missing[:5]}，多人 {extra[:5]}，重复 {dups[:5]}")
    res.add("emp_order", emp_order == want_ids, f"未按工号升序排列或员工数不符")

    bad_names = [k for k in want_ids if k in got_emps and got_emps[k]["name"] != want_rows[k]["name"]]
    res.add("emp_names", not bad_names and not missing, f"姓名不匹配：{bad_names[:5]}")

    for col_key, cn in [
        ("base", "基本工资"),
        ("allow", "补贴"),
        ("comm", "提成及调整"),
        ("deduct", "考勤扣款"),
        ("gross", "应发合计"),
    ]:
        wrong = []
        for k in want_ids:
            if k not in got_emps:
                continue
            gv = got_emps[k][col_key]
            wv = want_rows[k][col_key]
            if gv is None or abs(gv - wv) > 0.005:
                wrong.append((k, gv, round(wv, 2)))
        res.add(f"col_{col_key}", not wrong and not missing, f"{cn}偏差：{wrong[:4]}")

    if not res.add("total_row_present", total_row is not None, "缺少末尾 合计 行"):
        return res.to_dict()

    wt = t["totals"]
    got_t = {
        "base": _parse_num(total_row[c_base]),
        "allow": _parse_num(total_row[c_allow]),
        "comm": _parse_num(total_row[c_comm]),
        "deduct": _parse_num(total_row[c_ded]),
        "gross": _parse_num(total_row[c_gross]),
    }
    bad_tot = [
        (k, got_t[k], round(wt[k], 2))
        for k in ("base", "allow", "comm", "deduct", "gross")
        if got_t[k] is None or abs(got_t[k] - wt[k]) > 0.005
    ]
    res.add("total_row_values", not bad_tot, f"合计行偏差：{bad_tot}")

    return res.to_dict()
