"""常见错误：直接把备份包原地解压到 photos/，没有清理坏脚本留下的已改名残留，导致备份里的照片重复出现两份."""
from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

from solve import FIXED_SCRIPT


def apply(workdir: Path, seed: int) -> None:
    with tarfile.open(workdir / "backup" / "photos_before.tar.gz", "r:gz") as tf:
        tf.extractall(workdir)
    (workdir / "rename_photos.py").write_text(FIXED_SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, check=True)
