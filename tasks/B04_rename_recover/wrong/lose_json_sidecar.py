"""常见错误：连拍图片做了 _2/_3 编号，但把 .json 旁文件直接写到不带后缀的名字导致覆盖错位."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from solve import recover_photos_dir

LOSE_JSON_SCRIPT = '''"""只给图片加 _2/_3 编号，但 .json 仍写向无后缀名导致旁文件覆盖丢失."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import uuid
from collections import defaultdict
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
TZ_CN = dt.timezone(dt.timedelta(hours=8))


def rename_photos(photos_dir: Path | str) -> list[tuple[str, str]]:
    base = Path(photos_dir)
    entries = sorted(os.listdir(base))
    jsons = {Path(n).stem.lower(): n for n in entries if Path(n).suffix.lower() == ".json"}
    groups = defaultdict(list)
    for name in entries:
        p = base / name
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        jname = jsons.get(p.stem.lower())
        if not jname:
            continue
        meta = json.loads((base / jname).read_text(encoding="utf-8"))
        s = meta["taken_at"].strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        sec = dt.datetime.fromisoformat(s).astimezone(TZ_CN).strftime("%Y%m%d_%H%M%S")
        groups[sec].append((str(meta["photo_id"]), name, jname, p.suffix.lower()))

    token = uuid.uuid4().hex[:8]
    img_plan = []
    json_plan = []
    for sec, items in sorted(groups.items()):
        items.sort()
        for idx, (_pid, img_name, jname, ext_low) in enumerate(items, start=1):
            suffix = "" if idx == 1 else f"_{idx}"
            img_plan.append((img_name, f"{sec}{suffix}{ext_low}"))
            # Bug: forgets suffix on .json, overwriting sidecars for burst shots
            json_plan.append((jname, f"{sec}.json"))

    staged = []
    for i, (src, dst) in enumerate(img_plan):
        tmp = f".__t_{token}_{i}__"
        os.rename(base / src, base / tmp)
        staged.append((tmp, dst))
    for tmp, dst in staged:
        os.rename(base / tmp, base / dst)

    for jsrc, jdst in json_plan:
        if (base / jsrc).exists() and jsrc != jdst:
            os.replace(base / jsrc, base / jdst)
    return img_plan


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "photos"
    rename_photos(target)


if __name__ == "__main__":
    main()
'''


def apply(workdir: Path, seed: int) -> None:
    recover_photos_dir(workdir)
    (workdir / "rename_photos.py").write_text(LOSE_JSON_SCRIPT, encoding="utf-8")
    subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, check=True)
