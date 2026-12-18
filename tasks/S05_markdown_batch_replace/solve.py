"""Reference solution for S05: reads only workdir/更名说明.txt and workdir/项目手册.md."""
from __future__ import annotations

import re
from pathlib import Path

INLINE_RE = re.compile(r"`[^`\n]+`")


def _read_names(workdir: Path) -> tuple[str, str]:
    text = (workdir / "更名说明.txt").read_text(encoding="utf-8")
    old_m = re.search(r"旧(?:产品)?名(?:称)?[：:]\s*(\S+)", text)
    new_m = re.search(r"新(?:产品)?名(?:称)?[：:]\s*(\S+)", text)
    if not old_m or not new_m:
        raise ValueError("Cannot parse old/new product names from 更名说明.txt")
    return old_m.group(1).strip(), new_m.group(1).strip()


def _replace_outside_inline(line: str, old: str, new: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in INLINE_RE.finditer(line):
        parts.append(line[pos:m.start()].replace(old, new))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(line[pos:].replace(old, new))
    return "".join(parts)


def solve_impl(
    workdir: Path,
    seed: int,
    replace_in_fences: bool = False,
    replace_in_inline: bool = False,
    skip_toc: bool = False,
    toc_uses_old_name: bool = False,
    overwrite_orig: bool = False,
) -> None:
    old_name, new_name = _read_names(workdir)
    src = workdir / "项目手册.md"
    raw_lines = src.read_text(encoding="utf-8").splitlines()

    # Pass 1: replace text respecting code protection flags & collect TOC headings
    transformed: list[str] = []
    toc_lines: list[str] = []
    in_fence = False

    for ln in raw_lines:
        stripped = ln.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            transformed.append(ln.replace(old_name, new_name) if replace_in_fences else ln)
            continue

        if in_fence:
            transformed.append(ln.replace(old_name, new_name) if replace_in_fences else ln)
            continue

        if replace_in_inline:
            new_ln = ln.replace(old_name, new_name)
        else:
            new_ln = _replace_outside_inline(ln, old_name, new_name)
        transformed.append(new_ln)

        src_for_toc = ln if toc_uses_old_name else new_ln
        if src_for_toc.startswith("## "):
            toc_lines.append(f"- {src_for_toc[3:].strip()}")
        elif src_for_toc.startswith("### "):
            toc_lines.append(f"  - {src_for_toc[4:].strip()}")

    # Pass 2: substitute <!-- TOC --> placeholder
    final_lines: list[str] = []
    for ln in transformed:
        if not skip_toc and ln.strip() == "<!-- TOC -->":
            final_lines.extend(toc_lines)
        else:
            final_lines.append(ln)

    out_text = "\n".join(final_lines) + "\n"
    (workdir / "项目手册_新版.md").write_text(out_text, encoding="utf-8")
    if overwrite_orig:
        src.write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
