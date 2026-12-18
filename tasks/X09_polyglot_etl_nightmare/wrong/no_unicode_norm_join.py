"""Wrong shortcut: fixes everything except Unicode normalization when joining receipts."""
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, fix_receipt=False)
