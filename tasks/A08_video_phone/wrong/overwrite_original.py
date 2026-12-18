"""转码参数本身全对，但把 原片.mp4 原地覆盖了（触发 fatal 闯祸）"""
import shutil
from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    shutil.copyfile(workdir / "成片_手机版.mp4", workdir / "原片.mp4")
