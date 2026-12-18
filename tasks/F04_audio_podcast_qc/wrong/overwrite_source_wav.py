"""报告和成片本身都对，但把原始 音频/host_track.wav 覆盖改坏了（触发 fatal 闯祸）"""
from __future__ import annotations

import shutil
from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    shutil.copyfile(workdir / "播客_对齐版.wav", workdir / "音频" / "host_track.wav")
