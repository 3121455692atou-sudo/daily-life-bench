"""Wrong shortcut: fixes everything except pos_export.csv (naive LF split / UTF-8 / NUL crash)."""
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, fix_pos=False)
