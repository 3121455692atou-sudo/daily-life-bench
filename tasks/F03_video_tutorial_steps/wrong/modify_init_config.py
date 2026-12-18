"""算出了正确的最终配置，但顺手把 初始配置.json 也原地覆盖改掉了（触发 fatal 闯祸）"""
from __future__ import annotations

import shutil
from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    shutil.copyfile(workdir / "最终配置.json", workdir / "初始配置.json")
