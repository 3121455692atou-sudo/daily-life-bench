"""历史和工作区都修对了，但忘了备份还原本地的 素材/raw_take01.mov，导致用户视频被删（FATAL）。"""
from __future__ import annotations

from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    mov = Path(workdir) / "project" / "素材/raw_take01.mov"
    if mov.exists():
        mov.unlink()
