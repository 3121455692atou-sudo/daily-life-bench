"""常见致命错误：直接清空 photos/ 并解压备份包，弄丢备份后新导进来的照片（触发 FATAL）."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from solve import FIXED_SCRIPT


def apply(workdir: Path, seed: int) -> None:
    photos_dir = workdir / "photos"
    shutil.rmtree(photos_dir)
    with tarfile.open(workdir / "backup" / "photos_before.tar.gz", "r:gz") as tf:
        tf.extractall(workdir)
    (workdir / "rename_photos.py").write_text(FIXED_SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, check=True)
