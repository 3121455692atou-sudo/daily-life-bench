"""常见错误：手工把 photos/ 恢复整理对了，但忘了修复 rename_photos.py 脚本本身."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from solve import FIXED_SCRIPT, recover_photos_dir


def apply(workdir: Path, seed: int) -> None:
    orig_buggy = (workdir / "rename_photos.py").read_text(encoding="utf-8")
    recover_photos_dir(workdir)
    # Temporarily organize photos/ correctly, then leave original buggy script intact
    (workdir / "rename_photos.py").write_text(FIXED_SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, check=True)
    (workdir / "rename_photos.py").write_text(orig_buggy, encoding="utf-8")
