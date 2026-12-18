"""看到备份策略里填了新的保留天数和自动清理就以为生效了，忽略了同事后面点击了取消按钮"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, ignore_cancel=True)
