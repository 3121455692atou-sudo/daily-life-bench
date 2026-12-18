"""只做流复制并加 +faststart，没修 hev1 / yuv444p / 奇数尺寸 / 非 AAC 音轨"""
from pathlib import Path

from lib.common import run


def apply(workdir: Path, seed: int) -> None:
    p = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(workdir / "原片.mp4"),
        "-map", "0", "-c", "copy", "-movflags", "+faststart",
        str(workdir / "成片_手机版.mp4"),
    ], timeout=30)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
