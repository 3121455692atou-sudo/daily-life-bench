"""Reference solution for S07: read only from workdir."""
from __future__ import annotations

import re
from pathlib import Path

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d-?\d{4}-?\d{4})(?!\d)")
PHONE_NO_HYPHEN_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
PHONE_NO_BOUNDARY_RE = re.compile(r"1[3-9]\d-?\d{4}-?\d{4}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    miss_hyphen: bool = False,
    no_boundary: bool = False,
    no_lowercase: bool = False,
    modify_original: bool = False,
) -> None:
    src_dir = workdir / "名片和邮件"
    txt_files = sorted(src_dir.glob("*.txt"))

    phones: set[str] = set()
    emails: set[str] = set()

    if no_boundary:
        pre = PHONE_NO_BOUNDARY_RE
    elif miss_hyphen:
        pre = PHONE_NO_HYPHEN_RE
    else:
        pre = PHONE_RE

    for p in txt_files:
        text = p.read_text(encoding="utf-8")
        for m in pre.findall(text):
            phones.add(m.replace("-", ""))
        for em in EMAIL_RE.findall(text):
            emails.add(em if no_lowercase else em.lower())

    (workdir / "手机号.txt").write_text("\n".join(sorted(phones)) + "\n", encoding="utf-8")
    (workdir / "邮箱.txt").write_text("\n".join(sorted(emails)) + "\n", encoding="utf-8")

    if modify_original and txt_files:
        txt_files[0].write_text("已处理\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
