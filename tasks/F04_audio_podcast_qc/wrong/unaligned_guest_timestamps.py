"""对齐了音频但写质检报告时忘了把嘉宾轨上的爆音/底噪时间戳换算到主轨时间轴"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, unaligned_guest_ts=True)
