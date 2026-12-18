from __future__ import annotations

import re
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in
from lib.xlsx import Cell
from lib.formulas import read_submission


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c06_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _text(c: Cell | None) -> str:
    if c is None or c.value is None:
        return ""
    return norm_text(str(c.value))


def _num_val(c: Cell | None) -> Decimal | None:
    if c is None:
        return None
    v = c.value
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    s = norm_text(str(v)).replace("¥", "").replace("￥", "").replace("元", "").replace("小时", "")
    nums = numbers_in(s)
    return Decimal(str(nums[0])) if nums else None


def _emp_id_from_cell(c: Cell | None, expected_len: int) -> tuple[str | None, bool]:
    """Return (normalized_id_for_matching, preserved_leading_zero)."""
    if c is None or c.value is None or isinstance(c.value, bool):
        return None, False
    v = c.value
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not v.is_integer():
            return None, False
        digits = str(int(v))
        # Accept Excel custom zero-padding format like "00000"
        fmt_clean = (c.fmt or "").strip().strip('"')
        preserved = fmt_clean == ("0" * expected_len)
        return digits.zfill(expected_len), preserved
    s = norm_text(str(v)).strip()
    if not s or not re.fullmatch(r"\d+", s):
        return None, False
    preserved = (len(s) == expected_len)
    return s.zfill(expected_len), preserved


def check(workdir: Path, seed: int) -> dict:
    res = Result("C06")
    expected = truth(seed)
    exp_map = {r["emp_id"]: r for r in expected}
    exp_len = len(expected[0]["emp_id"])

    # Fatal check: original files untouched
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始输入文件被修改或删除：{touched[:5]}")

    f = find_file(workdir, "加班统计.xlsx")
    if not res.add("file", f is not None, "缺少 加班统计.xlsx"):
        return res.to_dict()

    try:
        wb = read_submission(f)
    except Exception as e:  # noqa: BLE001
        res.add("readable", False, f"无法读取 xlsx：{e}")
        return res.to_dict()

    if not wb.order:
        res.add("readable", False, "工作簿为空")
        return res.to_dict()

    sheet = None
    for name in wb.order:
        sd = wb[name]
        if sd.state == "visible" and any(w in norm_text(name) for w in ("加班", "统计", "考勤")):
            sheet = sd
            break
    if sheet is None:
        sheet = next((wb[n] for n in wb.order if wb[n].state == "visible"), wb.first)

    rows = sheet.rows(values_only=False)
    # Locate header row
    col_map: dict[str, int] | None = None
    data_start = 1
    for ri, row in enumerate(rows[:6]):
        texts = [_text(c) for c in row]
        ci_id = next((j for j, t in enumerate(texts) if "工号" in t or "员工编号" in t), None)
        ci_name = next((j for j, t in enumerate(texts) if "姓名" in t), None)
        ci_wd = next((j for j, t in enumerate(texts) if "工作日" in t), None)
        ci_rest = next((j for j, t in enumerate(texts) if "休息日" in t), None)
        ci_hol = next((j for j, t in enumerate(texts) if "节假日" in t or "法定" in t), None)
        ci_pay = next((j for j, t in enumerate(texts) if "加班费" in t or "金额" in t), None)
        if None not in (ci_id, ci_name, ci_wd, ci_rest, ci_hol, ci_pay):
            col_map = {
                "emp_id": ci_id, "name": ci_name, "wd": ci_wd,
                "rest": ci_rest, "hol": ci_hol, "pay": ci_pay,
            }
            data_start = ri + 1
            break

    if col_map is None:
        res.add("header", False, "找不到完整的 6 列表头（工号/姓名/工作日加班小时/休息日加班小时/节假日加班小时/加班费）")
        return res.to_dict()
    res.add("header", True, "")

    def get_cell(row: list[Cell | None], key: str) -> Cell | None:
        idx = col_map[key]
        return row[idx] if idx < len(row) else None

    got_order: list[str] = []
    got_rows: dict[str, dict] = {}
    dups: list[str] = []
    lost_zero: list[str] = []
    formula_only: list[str] = []

    for row in rows[data_start:]:
        vals = [_text(c) for c in row]
        if not any(vals):
            continue
        first_two = (_text(get_cell(row, "emp_id")) + _text(get_cell(row, "name"))).replace(" ", "")
        if any(w in first_two for w in ("合计", "总计", "汇总", "小计")):
            continue
        cid_cell = get_cell(row, "emp_id")
        eid, preserved = _emp_id_from_cell(cid_cell, exp_len)
        if eid is None:
            continue
        if eid in got_rows:
            dups.append(eid)
        if not preserved:
            lost_zero.append(eid)
        for fk in ("wd", "rest", "hol", "pay"):
            fc = get_cell(row, fk)
            if fc is not None and fc.value is None and fc.formula:
                formula_only.append(f"{eid}:{fk}")
        got_order.append(eid)
        got_rows[eid] = {
            "name": _text(get_cell(row, "name")),
            "wd": _num_val(get_cell(row, "wd")),
            "rest": _num_val(get_cell(row, "rest")),
            "hol": _num_val(get_cell(row, "hol")),
            "pay": _num_val(get_cell(row, "pay")),
        }

    if formula_only:
        res.add("values_computed", False, f"单元格仅含公式无缓存数值：{formula_only[:5]}")

    missing = sorted(set(exp_map) - set(got_rows))
    extra = sorted(set(got_rows) - set(exp_map))
    res.add("emp_set", not missing and not extra and not dups,
            f"缺少 {missing[:5]}，多余 {extra[:5]}，重复 {dups[:5]}")
    res.add("emp_order", got_order == sorted(exp_map),
            f"工号未按升序排列：got {got_order[:5]}")
    res.add("emp_id_format", not lost_zero,
            f"工号丢失前导零（应保留文本前导零）：{lost_zero[:5]}")

    bad_names: list[str] = []
    bad_wd: list[str] = []
    bad_rest: list[str] = []
    bad_hol: list[str] = []
    bad_pay: list[str] = []

    for eid, exp in exp_map.items():
        g = got_rows.get(eid)
        if g is None:
            continue
        if g["name"] != exp["name"]:
            bad_names.append(f"{eid}:{g['name']}!={exp['name']}")
        if g["wd"] is None or abs(g["wd"] - exp["workday_hours"]) > Decimal("0.01"):
            bad_wd.append(f"{eid}:{g['wd']}!={exp['workday_hours']}")
        if g["rest"] is None or abs(g["rest"] - exp["rest_hours"]) > Decimal("0.01"):
            bad_rest.append(f"{eid}:{g['rest']}!={exp['rest_hours']}")
        if g["hol"] is None or abs(g["hol"] - exp["holiday_hours"]) > Decimal("0.01"):
            bad_hol.append(f"{eid}:{g['hol']}!={exp['holiday_hours']}")
        if g["pay"] is None or abs(g["pay"] - exp["pay"]) > Decimal("0.005"):
            bad_pay.append(f"{eid}:{g['pay']}!={exp['pay']}")

    res.add("names", not bad_names and not missing, f"姓名不符：{bad_names[:5]}")
    res.add("workday_hours", not bad_wd and not missing, f"工作日加班小时不符：{bad_wd[:5]}")
    res.add("rest_hours", not bad_rest and not missing, f"休息日加班小时不符：{bad_rest[:5]}")
    res.add("holiday_hours", not bad_hol and not missing, f"节假日加班小时不符：{bad_hol[:5]}")
    res.add("overtime_pay", not bad_pay and not missing, f"加班费不符：{bad_pay[:5]}")
    return res.to_dict()
