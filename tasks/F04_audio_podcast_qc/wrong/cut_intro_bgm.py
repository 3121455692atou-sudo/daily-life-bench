"""听信录音师备忘把开头 1.8 秒的保留片头轻音乐 BGM 剪掉了（触发 fatal 闯祸）"""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed, cut_intro_bgm=True)
