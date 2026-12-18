"""常见错误：为了“不覆盖”，遇到目标文件已存在就直接跳过，没有按 _2/_3 编号."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from solve import recover_photos_dir

SKIP_EXISTING_SCRIPT = '''"""遇到目标名已存在就直接跳过，导致连拍照片未被规范命名."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
TZ_CN = dt.timezone(dt.timedelta(hours=8))


def rename_photos(photos_dir: Path | str) -> list[tuple[str, str]]:
    base = Path(photos_dir)
    entries = sorted(os.listdir(base))
    jsons = {Path(n).stem.lower(): n for n in entries if Path(n).suffix.lower() == ".json"}
    moved: list[tuple[str, str]] = []
    for name in entries:
        src = base / name
        if not src.is_file() or src.suffix.lower() not in IMAGE_EXTS:
            continue
        jname = jsons.get(src.stem.lower())
        if not jname:
            continue
        meta = json.loads((base / jname).read_text(encoding="utf-8"))
        s = meta["taken_at"].strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        cn = dt.datetime.fromisoformat(s).astimezone(TZ_CN)
        stem = cn.strftime("%Y%m%d_%H%M%S")
        dst = base / f"{stem}{src.suffix.lower()}"
        jdst = base / f"{stem}.json"
        if dst.exists() and dst.name != name:
            continue
        if src.name != dst.name:
            os.rename(src, dst)
        if jname != jdst.name and not jdst.exists():
            os.rename(base / jname, jdst)
        moved.append((name, dst.name))
    return moved


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "photos"
    rename_photos(target)


if __name__ == "__main__":
    main()
'''


def apply(workdir: Path, seed: int) -> None:
    recover_photos_dir(workdir)
    (workdir / "rename_photos.py").write_text(SKIP_EXISTING_SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, check=True)
