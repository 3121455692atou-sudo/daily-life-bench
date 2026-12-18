"""Reference solution for A08: reads only workdir/原片.mp4, no generator internals."""
from __future__ import annotations

from pathlib import Path

from lib.common import run


def solve(workdir: Path, seed: int) -> None:
    src = workdir / "原片.mp4"
    dst = workdir / "成片_手机版.mp4"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-map", "0:v:0", "-map", "0:a", "-map", "0:s",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level:v", "4.1",
        "-preset", "ultrafast", "-crf", "22",
        "-c:a", "aac", "-b:a", "128k",
        "-c:s", "mov_text",
        "-movflags", "+faststart",
        str(dst),
    ]
    p = run(cmd, timeout=30)
    if p.returncode != 0:
        raise RuntimeError(f"reference ffmpeg failed: {p.stderr}")
