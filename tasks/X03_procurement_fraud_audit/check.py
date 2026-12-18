"""Grader for X03_procurement_fraud_audit."""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, labeled_value, norm_text, numbers_in, read_text_any

DOC_RE = re.compile(r"\b(?:PO|BX)-\d{6}-\d{3}\b", re.IGNORECASE)


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_x03_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(workdir: Path, seed: int) -> dict:
    res = Result("X03")
    t = truth(seed)

    # Fatal check: original input files must not be modified or deleted
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:6]}")

    f = find_file(workdir, "审计结论.txt")
    if not res.add("file", f is not None, "缺少 审计结论.txt"):
        return res.to_dict()
    text = read_text_any(f)

    # 1. 违规单据号
    v_ids_raw = labeled_value(text, ["违规单据号", "违规单号", "违规单据"]) or ""
    found_ids = [m.group(0).upper() for m in DOC_RE.finditer(norm_text(v_ids_raw))]
    want_ids = sorted(t["violation_ids"])
    missing = sorted(set(want_ids) - set(found_ids))
    extra = sorted(set(found_ids) - set(want_ids))
    dups = len(found_ids) != len(set(found_ids))
    ids_ok = (not missing) and (not extra) and (not dups)
    res.add(
        "violation_ids",
        ids_ok,
        f"漏报 {missing}，误报 {extra}" + ("（含重复单号）" if dups else ""),
    )

    # 2. 银行流水缺失金额
    v_gap_raw = labeled_value(text, ["银行流水缺失金额", "流水缺失金额", "缺失支出金额", "缺失金额"]) or ""
    gap_nums = numbers_in(v_gap_raw.replace("¥", "").replace("￥", ""))
    got_gap = gap_nums[0] if gap_nums else None
    res.add(
        "bank_gap",
        got_gap is not None and abs(got_gap - t["bank_gap"]) <= 0.005,
        f"got {got_gap!r}, want {t['bank_gap']:.2f}",
    )

    # 3. 关联账户涉事员工（当前姓名）
    v_emp_raw = labeled_value(text, ["关联账户涉事员工", "关联涉事员工", "涉事员工"]) or ""
    emp_clean = re.sub(r"[（(][^）)]*[）)]", "", norm_text(v_emp_raw)).strip()
    emp_clean = re.sub(r"[。.,，;；]+$", "", emp_clean).strip()
    emp_ok = (emp_clean == t["rel_new_name"])
    res.add(
        "related_employee",
        emp_ok,
        f"got {v_emp_raw!r} (parsed {emp_clean!r}), want {t['rel_new_name']!r}",
    )

    # 4. 重复报销发票号
    v_inv_raw = labeled_value(text, ["重复报销发票号", "重复发票号", "重复报销发票"]) or ""
    inv_digits = "".join(re.findall(r"\d+", norm_text(v_inv_raw)))
    # Accept exact 20-digit match anywhere in the extracted line
    inv_ok = (t["dup_invoice"] in re.findall(r"\d{16,24}", re.sub(r"\s+", "", norm_text(v_inv_raw)))) or (inv_digits == t["dup_invoice"])
    res.add(
        "dup_invoice",
        inv_ok,
        f"got {v_inv_raw!r}, want {t['dup_invoice']!r}",
    )

    # 5. 确凿多付或异常总额
    v_tot_raw = labeled_value(text, ["确凿多付或异常总额", "异常总额", "多付或异常总额"]) or ""
    tot_nums = numbers_in(v_tot_raw.replace("¥", "").replace("￥", ""))
    got_tot = tot_nums[0] if tot_nums else None
    res.add(
        "total_abnormal",
        got_tot is not None and abs(got_tot - t["total_abnormal"]) <= 0.005,
        f"got {got_tot!r}, want {t['total_abnormal']:.2f}",
    )

    return res.to_dict()
