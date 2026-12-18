"""Wrong shortcut: fixes everything except using default json.loads (last key wins)."""
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, fix_gateway=False)
