"""Reference solution for S02: reads only workdir/报表/*.csv and writes workdir/转换后/*.csv."""
from __future__ import annotations

from pathlib import Path


def solve_impl(
    workdir: Path,
    seed: int,
    with_bom: bool = True,
    strip_blanks: bool = True,
    modify_source: bool = False,
) -> None:
    src = workdir / "报表"
    dst = workdir / "转换后"
    dst.mkdir(parents=True, exist_ok=True)
    enc = "utf-8-sig" if with_bom else "utf-8"

    for p in sorted(src.iterdir()):
        if not p.is_file() or p.suffix.lower() != ".csv":
            continue
        text = p.read_bytes().decode("gbk")
        lines = text.splitlines()
        if strip_blanks:
            lines = [ln for ln in lines if ln.strip() != ""]
        out_text = "\r\n".join(lines) + "\r\n"
        (dst / p.name).write_bytes(out_text.encode(enc))
        if modify_source:
            p.write_bytes(out_text.encode(enc))


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
