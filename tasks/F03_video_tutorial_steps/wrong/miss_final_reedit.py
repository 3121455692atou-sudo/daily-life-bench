"""没看到视频最后 3 秒切回告警通知页把重试次数又改了一遍并重新保存"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, cutoff_sec=22.0)
