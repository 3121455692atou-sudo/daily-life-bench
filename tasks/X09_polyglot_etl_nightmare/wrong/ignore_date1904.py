"""Wrong shortcut: fixes everything except mac_sales.xlsx date1904 epoch detection."""
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, fix_excel=False)
