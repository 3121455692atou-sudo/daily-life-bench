"""只看到带宽限速滑块被拉到高点停顿，没注意到后面又往回拉到目标值才保存"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, slider_peak=True)
