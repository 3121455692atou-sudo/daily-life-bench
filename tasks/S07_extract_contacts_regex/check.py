"""Checker for S07: extract_contacts_regex."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_s07_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _read_lines(path: Path) -> list[str]:
    text = read_text_any(path)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def check(workdir: Path, seed: int) -> dict:
    res = Result("S07")
    t = truth(seed)

    # Fatal check: original directory must remain untouched
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    extra_orig = [k for k in now if k.startswith("名片和邮件/") and k not in orig]
    if touched or extra_orig:
        res.fatal(f"原目录 名片和邮件/ 被改动或增删文件：changed={touched}, extra={extra_orig}")

    f_phone = find_file(workdir, "手机号.txt")
    f_email = find_file(workdir, "邮箱.txt")

    if res.add("phone_file", f_phone is not None, "找不到 手机号.txt"):
        got_p = _read_lines(f_phone)
        want_p = t["phones"]
        missing_p = sorted(set(want_p) - set(got_p))
        extra_p = sorted(set(got_p) - set(want_p))
        res.add(
            "phones_set",
            set(got_p) == set(want_p),
            f"手机号集合不一致：缺失 {missing_p[:5]}，多出 {extra_p[:5]}",
        )
        res.add(
            "phones_sorted_dedupe",
            got_p == want_p,
            f"手机号未去重或未按字典序升序排列（共 {len(got_p)} 行，应为 {len(want_p)} 行）",
        )

    if res.add("email_file", f_email is not None, "找不到 邮箱.txt"):
        got_e = _read_lines(f_email)
        want_e = t["emails"]
        missing_e = sorted(set(want_e) - set(got_e))
        extra_e = sorted(set(got_e) - set(want_e))
        res.add(
            "emails_lowercase",
            all(x == x.lower() for x in got_e),
            "邮箱未全部转为小写",
        )
        res.add(
            "emails_set",
            set(got_e) == set(want_e),
            f"邮箱集合不一致：缺失 {missing_e[:5]}，多出 {extra_e[:5]}",
        )
        res.add(
            "emails_sorted_dedupe",
            got_e == want_e,
            f"邮箱未去重或未按字典序升序排列（共 {len(got_e)} 行，应为 {len(want_e)} 行）",
        )

    return res.to_dict()
