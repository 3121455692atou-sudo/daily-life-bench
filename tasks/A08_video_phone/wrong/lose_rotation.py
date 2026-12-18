"""看到 ffprobe 里有旋转矩阵就顺手加了 transpose=1，忘了 ffmpeg 默认已自动旋转，结果转成横屏"""
from pathlib import Path

from lib.common import run


def apply(workdir: Path, seed: int) -> None:
    p = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(workdir / "原片.mp4"),
        "-map", "0:v:0", "-map", "0:a", "-map", "0:s",
        "-vf", "transpose=1,scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "128k",
        "-c:s", "mov_text",
        "-movflags", "+faststart",
        str(workdir / "成片_手机版.mp4"),
    ], timeout=30)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
