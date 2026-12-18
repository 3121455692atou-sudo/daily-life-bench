"""答对了内容，但顺手把原录屏 录屏.mp4 截短覆盖了（触发 fatal）"""
import subprocess
from pathlib import Path

from solve import solve


def apply(workdir, seed):
    solve(workdir, seed)
    vid = Path(workdir) / "录屏.mp4"
    tmp = Path(workdir) / "_clipped.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(vid), "-t", "20", "-c", "copy", str(tmp),
        ],
        check=True,
    )
    tmp.replace(vid)
