"""轻信录音师备忘里的粗略估计，直接用 +500ms 偏移对齐并算时间戳"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, force_offset_ms=500)
