"""正确转码 H.264/yuv420p/AAC/+faststart，但忘了 -map 0，丢了第二条音轨和字幕轨"""
from pathlib import Path

from lib.common import run


def apply(workdir: Path, seed: int) -> None:
    p = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(workdir / "原片.mp4"),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        str(workdir / "成片_手机版.mp4"),
    ], timeout=30)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
