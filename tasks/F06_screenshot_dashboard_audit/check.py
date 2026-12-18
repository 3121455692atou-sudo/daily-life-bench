"""Checker for F06_screenshot_dashboard_audit."""
from __future__ import annotations

import re
from pathlib import Path

from gen import truth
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


def _norm_weekday(s: str) -> str | None:
    s = re.sub(r"\s+", "", norm_text(s))
    m = re.search(r"(?:周|星期|礼拜)([一二三四五六日天])", s)
    if not m:
        return None
    d = m.group(1)
    if d == "天":
        d = "日"
    return f"周{d}"


def check(workdir: Path, seed: int) -> dict:
    res = Result("F06")
    t = truth(seed)

    # 1) Integrity check on 核对说明.txt and all files in 截图/ (fatal if modified/deleted/overwritten)
    src_ok = True
    for rel, exp_sha in t["src_hashes"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != exp_sha:
            src_ok = False
            res.fatal(f"modified or deleted original source file: {rel}")
            break
    shot_dir = workdir / "截图"
    if shot_dir.is_dir() and src_ok:
        expected_shots = {k for k in t["src_hashes"] if k.startswith("截图/")}
        actual_shots = {p.relative_to(workdir).as_posix() for p in shot_dir.rglob("*") if p.is_file()}
        if actual_shots != expected_shots:
            src_ok = False
            res.fatal("modified contents of 截图/ directory (added or removed files)")
    res.add("source_intact", src_ok, "原始截图与核对说明保持不变")

    # 2) Check 审计结果.txt
    out_path = find_file(workdir, "审计结果.txt")
    if not res.add("file_exists", out_path is not None, "缺少 审计结果.txt"):
        return res.to_dict()

    text = read_text_any(out_path)

    v = labeled_value(text, ["长图去重有效订单数", "去重有效订单数", "有效订单数"]) or ""
    nums = numbers_in(v)
    got_cnt = nums[0] if nums else None
    res.add(
        "long_valid_count",
        got_cnt is not None and int(got_cnt) == got_cnt and int(got_cnt) == t["long_valid_count"],
        f"got {got_cnt!r}, expected {t['long_valid_count']}",
    )

    v = labeled_value(text, ["长图去重有效总额", "去重有效总额", "长图有效总额"]) or ""
    nums = numbers_in(v)
    got_long = nums[0] if nums else None
    exp_long = t["long_valid_cents"] / 100.0
    res.add(
        "long_valid_total",
        got_long is not None and close(got_long, exp_long, 0.011),
        f"got {got_long!r}, expected {exp_long:.2f}",
    )

    v = labeled_value(text, ["图表扣除测试单后周三金额", "扣除测试单后周三金额", "周三净额", "周三金额"]) or ""
    nums = numbers_in(v)
    got_wed = nums[0] if nums else None
    res.add(
        "chart_wed_net",
        got_wed is not None and close(got_wed, t["wed_net"], 0.11),
        f"got {got_wed!r}, expected {t['wed_net']:.1f}",
    )

    v = labeled_value(text, ["图表转化率最高日", "转化率最高日", "最高转化率日"]) or ""
    got_day = _norm_weekday(v)
    res.add(
        "chart_conv_peak_day",
        got_day == t["conv_peak_day"],
        f"got {got_day!r}, expected {t['conv_peak_day']!r}",
    )

    v = labeled_value(text, ["全渠道最终实收总额", "全渠道实收总额", "最终实收总额"]) or ""
    nums = numbers_in(v)
    got_grand = nums[0] if nums else None
    exp_grand = t["grand_total_cents"] / 100.0
    res.add(
        "grand_total",
        got_grand is not None and close(got_grand, exp_grand, 0.011),
        f"got {got_grand!r}, expected {exp_grand:.2f}",
    )

    return res.to_dict()
