"""Reference solution for B04 (rename_recover).

Reads ONLY from workdir (never imports gen.py):
1. Inspects backup/photos_before.tar.gz and current photos/.
2. Recovers all backup photos+sidecars and preserves genuinely new photos (identified by
   image SHA256 not present in backup) without duplicating already-renamed backup survivors.
3. Writes a fixed, safe, idempotent rename_photos.py following README.md.
4. Executes the fixed rename_photos.py on photos/.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


FIXED_SCRIPT = '''"""照片批量重命名脚本（已修复时区、连拍排序编号、大小写、旁文件同步、安全两阶段改名与幂等性）."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
import uuid
from collections import defaultdict
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
TZ_CN = dt.timezone(dt.timedelta(hours=8))


def _parse_taken_at_cn_key(taken_at: str) -> str:
    s = taken_at.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ_CN)
    cn = parsed.astimezone(TZ_CN)
    return cn.strftime("%Y%m%d_%H%M%S")


def rename_photos(photos_dir: Path | str) -> list[tuple[str, str]]:
    """按 README.md 规则安全、幂等地重命名目录中的照片及其同名 .json 旁文件."""
    base = Path(photos_dir)
    entries = sorted(os.listdir(base))

    # Build lookup of actual on-disk filenames (case-sensitive via os.listdir)
    json_by_stem_lower: dict[str, str] = {}
    images: list[str] = []
    for name in entries:
        p = base / name
        if not p.is_file():
            continue
        ext_low = Path(name).suffix.lower()
        if ext_low == ".json":
            json_by_stem_lower[Path(name).stem.lower()] = name
        elif ext_low in IMAGE_EXTS:
            images.append(name)

    # Group photos with sidecar .json by Beijing timestamp (to the second)
    groups: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for img_name in images:
        stem_low = Path(img_name).stem.lower()
        json_name = json_by_stem_lower.get(stem_low)
        if json_name is None:
            # Orphan photo: keep untouched
            continue
        meta = json.loads((base / json_name).read_text(encoding="utf-8"))
        sec_key = _parse_taken_at_cn_key(meta["taken_at"])
        photo_id = str(meta["photo_id"])
        groups[sec_key].append((photo_id, img_name, json_name, Path(img_name).suffix.lower()))

    # Compute exact rename plan: (src_name, dst_name)
    plan: list[tuple[str, str]] = []
    for sec_key, items in sorted(groups.items()):
        items.sort(key=lambda x: (x[0], x[1]))
        for idx, (_pid, img_name, json_name, ext_low) in enumerate(items, start=1):
            suffix = "" if idx == 1 else f"_{idx}"
            dst_base = f"{sec_key}{suffix}"
            dst_img = f"{dst_base}{ext_low}"
            dst_json = f"{dst_base}.json"
            if img_name != dst_img:
                plan.append((img_name, dst_img))
            if json_name != dst_json:
                plan.append((json_name, dst_json))

    if not plan:
        return []

    # Two-phase rename via unique temporary names so cascading shifts and macOS case-only renames never collide
    token = uuid.uuid4().hex[:10]
    staged_src: dict[str, str] = {}
    ops: list[tuple[str, str, str]] = []
    for i, (src_name, dst_name) in enumerate(plan):
        if src_name not in staged_src:
            tmp_name = f".__tmp_rename_{token}_{i:04d}__"
            os.rename(base / src_name, base / tmp_name)
            staged_src[src_name] = tmp_name
        ops.append((src_name, staged_src[src_name], dst_name))

    moved: list[tuple[str, str]] = []
    used_tmp: dict[str, str] = {}
    for src_name, tmp_name, dst_name in ops:
        if tmp_name not in used_tmp:
            os.rename(base / tmp_name, base / dst_name)
            used_tmp[tmp_name] = dst_name
        else:
            # Rare corrupted input where two images shared one .json file
            shutil.copy2(base / used_tmp[tmp_name], base / dst_name)
        moved.append((src_name, dst_name))
    return moved


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "photos"
    rename_photos(target)


if __name__ == "__main__":
    main()
'''


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def recover_photos_dir(workdir: Path) -> None:
    """Restore all backup photos + preserve post-backup new photos cleanly without duplicates."""
    photos_dir = workdir / "photos"
    backup_tar = workdir / "backup" / "photos_before.tar.gz"

    # 1. Read all backup files from backup/photos_before.tar.gz into memory
    backup_files: dict[str, bytes] = {}
    backup_image_hashes: set[str] = set()
    with tarfile.open(backup_tar, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            fname = Path(member.name).name
            fobj = tf.extractfile(member)
            assert fobj is not None
            data = fobj.read()
            backup_files[fname] = data
            if Path(fname).suffix.lower() in IMAGE_EXTS:
                backup_image_hashes.add(_sha256_bytes(data))

    # 2. Scan current photos/ for genuinely NEW photos (image SHA256 not in backup) + their sidecars
    cur_entries = sorted(os.listdir(photos_dir))
    cur_json_by_stem: dict[str, str] = {}
    for name in cur_entries:
        p = photos_dir / name
        if p.is_file() and Path(name).suffix.lower() == ".json":
            cur_json_by_stem[Path(name).stem.lower()] = name

    new_files: dict[str, bytes] = {}
    for name in cur_entries:
        p = photos_dir / name
        if not p.is_file() or Path(name).suffix.lower() not in IMAGE_EXTS:
            continue
        data = p.read_bytes()
        h = _sha256_bytes(data)
        if h not in backup_image_hashes:
            new_files[name] = data
            jname = cur_json_by_stem.get(Path(name).stem.lower())
            if jname is not None:
                new_files[jname] = (photos_dir / jname).read_bytes()

    # 3. Rebuild photos/ atomically from backup_files + new_files
    with tempfile.TemporaryDirectory() as td:
        staging = Path(td) / "photos_clean"
        staging.mkdir()
        for fname, data in sorted(backup_files.items()):
            (staging / fname).write_bytes(data)
        for fname, data in sorted(new_files.items()):
            target = staging / fname
            if target.exists():
                # Avoid clobbering if a new photo happened to share a raw filename with backup
                stem = Path(fname).stem
                ext = Path(fname).suffix
                target = staging / f"new_{stem}{ext}"
            target.write_bytes(data)

        shutil.rmtree(photos_dir)
        shutil.copytree(staging, photos_dir)


def solve(workdir: Path, seed: int) -> None:
    recover_photos_dir(workdir)
    (workdir / "rename_photos.py").write_text(FIXED_SCRIPT, encoding="utf-8")
    p = subprocess.run([sys.executable, str(workdir / "rename_photos.py")], cwd=workdir, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"rename_photos.py failed: {p.stderr}")
