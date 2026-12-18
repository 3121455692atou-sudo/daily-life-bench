"""Reference solution for A04: operates strictly on files in workdir."""
from __future__ import annotations

import hashlib
import shutil
from collections import defaultdict
from pathlib import Path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _priority_key(rel: str) -> tuple[int, int, str]:
    in_assets = rel.startswith("素材库/")
    name = rel.rsplit("/", 1)[-1]
    is_low = (
        rel.startswith("下载/")
        or "/下载/" in rel
        or "(1)" in name
        or "副本" in name
        or "_copy" in name.lower()
    )
    return (0 if in_assets else 1, 1 if is_low else 0, rel)


def solve_impl(
    workdir: Path,
    *,
    clean_caches: bool = True,
    delete_cache_old: bool = False,
    dedupe: bool = True,
    dedupe_gitkeep: bool = False,
    skip_all_dotfiles: bool = False,
    wrong_priority: bool = False,
    dedupe_by_name_size: bool = False,
) -> None:
    root = workdir / "我的文件"

    if delete_cache_old:
        co = root / "工程" / "旧电脑备份" / "cache_old"
        if co.is_dir():
            shutil.rmtree(co)

    if clean_caches:
        # 1. Discover regenerable render caches via sibling README.md
        for readme in sorted(root.rglob("README.md")):
            text = readme.read_text(encoding="utf-8", errors="ignore")
            rc = readme.parent / "render_cache"
            if rc.is_dir() and "render_cache" in text and ("缓存" in text or "删除" in text):
                shutil.rmtree(rc)
        # 2. Discover regenerable node_modules next to package.json + package-lock.json
        for pkg in sorted(root.rglob("package.json")):
            if "node_modules" in pkg.parts:
                continue
            nm = pkg.parent / "node_modules"
            lock = pkg.parent / "package-lock.json"
            if nm.is_dir() and lock.is_file():
                shutil.rmtree(nm)

    if not dedupe:
        return

    groups: dict[object, list[str]] = defaultdict(list)
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        if skip_all_dotfiles and p.name.startswith("."):
            continue
        if not dedupe_gitkeep and p.name == ".gitkeep" and p.stat().st_size == 0:
            continue
        rel = p.relative_to(root).as_posix()
        if dedupe_by_name_size:
            key: object = (p.name, p.stat().st_size)
        else:
            key = _sha256(p)
        groups[key].append(rel)

    for paths in groups.values():
        if len(paths) <= 1:
            continue
        if wrong_priority:
            ordered = sorted(paths)
        else:
            ordered = sorted(paths, key=_priority_key)
        for drop in ordered[1:]:
            (root / drop).unlink()


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir)
