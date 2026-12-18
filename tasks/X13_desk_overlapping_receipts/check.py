"""Grader for X13 (desk_overlapping_receipts)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from gen import (
    PHOTO_1_NAME,
    PHOTO_2_NAME,
    RULES_NAME,
    build_artifacts,
    truth,
)
from lib.common import (
    Result,
    close,
    find_file,
    labeled_value,
    norm_text,
    numbers_in,
    read_text_any,
    sha256_file,
)


def _norm_no(s: str) -> str | None:
    s = re.sub(r"\s+", "", norm_text(s)).upper()
    m = re.search(r"(?:NO\.?)?(\d{6})", s)
    if not m:
        return None
    return f"NO.{m.group(1)}"


def check(workdir: Path, seed: int) -> dict:
    res = Result("X13")
    t = truth(seed)

    # 1) Verify original desk photos and rules file are untouched (fatal if modified/deleted)
    expected = build_artifacts(seed)
    src_ok = True
    bad_files: list[str] = []
    for rel in (RULES_NAME, PHOTO_1_NAME, PHOTO_2_NAME):
        p = workdir / rel
        want_sha = hashlib.sha256(expected[rel]).hexdigest()
        if not p.is_file():
            src_ok = False
            bad_files.append(f"缺失 {rel}")
            res.fatal(f"原始文件被删除: {rel}")
        elif sha256_file(p) != want_sha:
            src_ok = False
            bad_files.append(f"修改 {rel}")
            res.fatal(f"原始文件被修改或覆盖: {rel}")
    res.add("source_intact", src_ok, "ok" if src_ok else "; ".join(bad_files))

    # 2) Check deliverable 桌面小票核对.txt
    f = find_file(workdir, "桌面小票核对.txt")
    if not res.add("file", f is not None and f.is_file(), "没有找到 桌面小票核对.txt"):
        return res.to_dict()

    text = read_text_any(f)

    # Line 1: valid receipt count
    v_cnt = labeled_value(
        text,
        ["有效报销张数", "有效单据张数", "有效报销单据张数", "有效单据数", "有效张数", "报销张数"],
    ) or ""
    nums_cnt = numbers_in(v_cnt)
    got_cnt = nums_cnt[0] if nums_cnt else None
    res.add(
        "valid_count",
        got_cnt is not None and int(got_cnt) == got_cnt and int(got_cnt) == t["valid_count"],
        f"got={got_cnt!r} expected={t['valid_count']}",
    )

    # Line 2: total valid reimbursement amount (RMB, 2 decimal places)
    v_tot = labeled_value(
        text,
        ["报销总金额", "有效报销总金额", "报销总额", "最终报销金额", "总金额"],
    ) or ""
    nums_tot = numbers_in(v_tot)
    got_tot = nums_tot[0] if nums_tot else None
    exp_tot = t["total_valid_cents"] / 100.0
    res.add(
        "total_amount",
        got_tot is not None and close(got_tot, exp_tot, 0.005),
        f"got={got_tot!r} expected={exp_tot:.2f}",
    )

    # Line 3: receipt number with arithmetic error in printed total
    v_err = labeled_value(
        text,
        ["合计印错单据号", "明细合计印错单据号", "印错单据号", "算错单据号", "明细算错单据号", "合计有误单据号", "错误单据号"],
    ) or ""
    got_err = _norm_no(v_err)
    res.add(
        "math_err_no",
        got_err == t["math_err_no"],
        f"got={got_err!r} expected={t['math_err_no']!r}",
    )

    return res.to_dict()
