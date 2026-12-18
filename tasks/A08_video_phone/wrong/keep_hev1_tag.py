"""改用 libx265 yuv420p 转码但忘了加 -tag:v hvc1（保留默认 hev1，苹果设备/Safari 拒播）"""
from pathlib import Path

from lib.common import run


def apply(workdir: Path, seed: int) -> None:
    p = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(workdir / "原片.mp4"),
        "-map", "0:v:0", "-map", "0:a", "-map", "0:s",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx265", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-x265-params", "rc-lookahead=1:ref=1:bframes=0:no-sao=1:no-deblock=1:aq-mode=0:ctu=32:log-level=error",
        "-c:a", "aac", "-b:a", "128k",
        "-c:s", "mov_text",
        "-movflags", "+faststart",
        str(workdir / "成片_手机版.mp4"),
    ], timeout=30)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
