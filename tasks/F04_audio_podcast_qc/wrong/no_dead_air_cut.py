"""写对了质检报告并对齐了双轨，但导出成片时忘了把超过 3 秒的超长冷场裁短成 0.5 秒"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, skip_dead_air_cut=True)
