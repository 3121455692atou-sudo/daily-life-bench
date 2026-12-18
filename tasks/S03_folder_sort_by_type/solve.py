"""Reference solution for S03: reads only workdir/桌面备份/ and copies into workdir/已整理/."""
from __future__ import annotations

import shutil
import unicodedata
from pathlib import Path

CATEGORIES = ("文档", "图片", "表格", "压缩包", "其他")
EXT_MAP = {
    ".docx": "文档",
    ".pdf": "文档",
    ".txt": "文档",
    ".md": "文档",
    ".jpg": "图片",
    ".jpeg": "图片",
    ".png": "图片",
    ".webp": "图片",
    ".xlsx": "表格",
    ".csv": "表格",
    ".zip": "压缩包",
    ".tar.gz": "压缩包",
}


def _classify(name: str, ignore_targz: bool = False) -> str:
    low = name.lower()
    if not ignore_targz and low.endswith(".tar.gz"):
        return "压缩包"
    return EXT_MAP.get(Path(low).suffix, "其他")


def _split_name(name: str) -> tuple[str, str]:
    if name.lower().endswith(".tar.gz"):
        return name[:-7], name[-7:]
    p = Path(name)
    return p.stem, p.suffix


def solve_impl(
    workdir: Path,
    seed: int,
    overwrite_dups: bool = False,
    miss_subdirs: bool = False,
    ignore_targz: bool = False,
    move_files: bool = False,
) -> None:
    src = workdir / "桌面备份"
    dst = workdir / "已整理"
    for cat in CATEGORIES:
        (dst / cat).mkdir(parents=True, exist_ok=True)

    if miss_subdirs:
        files = [p for p in src.iterdir() if p.is_file() and not p.name.startswith(".")]
    else:
        files = [p for p in src.rglob("*") if p.is_file() and not p.name.startswith(".")]

    files.sort(key=lambda p: unicodedata.normalize("NFC", p.relative_to(src).as_posix()))

    seen_counts: dict[tuple[str, str], int] = {}
    for p in files:
        name = unicodedata.normalize("NFC", p.name)
        cat = _classify(name, ignore_targz=ignore_targz)
        if overwrite_dups:
            target = dst / cat / name
        else:
            key = (cat, name.lower())
            cnt = seen_counts.get(key, 0)
            seen_counts[key] = cnt + 1
            if cnt == 0:
                target_name = name
            else:
                stem, ext = _split_name(name)
                target_name = f"{stem}_{cnt}{ext}"
            target = dst / cat / target_name
        if move_files:
            shutil.move(str(p), str(target))
        else:
            shutil.copy2(p, target)


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
