"""Checker for S09: log_error_count."""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, labeled_value, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_s09_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_int_label(text: str, labels: list[str]) -> int | None:
    v = labeled_value(text, labels)
    if v is None:
        return None
    nums = numbers_in(v)
    if not nums:
        return None
    n = nums[0]
    return int(n) if float(n).is_integer() else None


def _parse_top_entry(raw: str | None) -> tuple[int | None, str]:
    if not raw:
        return None, ""
    s = norm_text(raw)
    # Expected "<count> | <message>", also lenient to "次" suffix or ":", "-", ","
    m = re.match(r"^(\d+)\s*(?:次|条)?\s*(?:[|｜:：\-—,，]\s*|\s+)(.+)$", s)
    if m:
        return int(m.group(1)), norm_text(m.group(2))
    return None, s


def check(workdir: Path, seed: int) -> dict:
    res = Result("S09")
    t = truth(seed)

    # Fatal check: app.log must not be modified or deleted
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原日志文件被改动或删除：{touched}")

    f = find_file(workdir, "日志统计.txt")
    if not res.add("file", f is not None, "找不到 日志统计.txt"):
        return res.to_dict()

    text = read_text_any(f)

    for lvl in ("INFO", "WARN", "ERROR"):
        got = _parse_int_label(text, [lvl, lvl.lower()])
        want = t[lvl]
        res.add(f"count_{lvl.lower()}", got == want, f"{lvl} 行数不对：got {got!r} vs want {want!r}")

    for idx, (want_msg, want_cnt) in enumerate(t["top5"], start=1):
        raw = labeled_value(text, [f"TOP{idx}", f"Top{idx}", f"top{idx}", f"TOP {idx}", f"Top {idx}"])
        got_cnt, got_msg = _parse_top_entry(raw)
        ok = got_cnt == want_cnt and norm_text(got_msg) == norm_text(want_msg)
        res.add(
            f"top{idx}",
            ok,
            f"TOP{idx} 不匹配：got ({got_cnt!r}, {got_msg!r}) vs want ({want_cnt!r}, {want_msg!r})",
        )

    return res.to_dict()
