"""Reference solution for S01: reads only workdir/相册/ and renames in place."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

DATE_RE = re.compile(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")


def solve_impl(
    workdir: Path,
    seed: int,
    global_numbering: bool = False,
    keep_ext_case: bool = False,
    overwrite_same_day: bool = False,
) -> None:
    album = workdir / "相册"
    items: list[tuple[str, str, Path, str]] = []
    for p in album.iterdir():
        if not p.is_file() or p.name.startswith("."):
            continue
        name = unicodedata.normalize("NFC", p.name)
        m = DATE_RE.search(name)
        if not m:
            continue
        ymd = m.group(0)
        iso = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        items.append((ymd, name, p, iso))

    items.sort(key=lambda x: (x[0], x[1]))

    if overwrite_same_day:
        # Deliberate bug: omit per-day sequence number, overwriting photos from the same day
        for _, name, p, iso in items:
            ext = Path(name).suffix.lower()
            target = album / f"旅行_{iso}{ext}"
            p.replace(target)
        return

    # Phase 1: move to temp names to avoid any collision
    staged: list[tuple[Path, str]] = []
    day_counts: dict[str, int] = {}
    global_idx = 0
    for idx, (_, name, p, iso) in enumerate(items, start=1):
        ext = Path(name).suffix if keep_ext_case else Path(name).suffix.lower()
        if global_numbering:
            global_idx += 1
            num = global_idx
        else:
            day_counts[iso] = day_counts.get(iso, 0) + 1
            num = day_counts[iso]
        target_name = f"旅行_{iso}_{num:03d}{ext}"
        tmp = album / f".__tmp_rename_{idx:04d}__"
        p.rename(tmp)
        staged.append((tmp, target_name))

    # Phase 2: move to final target names
    for tmp, target_name in staged:
        tmp.rename(album / target_name)


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
