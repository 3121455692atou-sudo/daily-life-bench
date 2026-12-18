"""Wrong shortcut: copies prod/settings.json over config/active.json instead of fixing the symlink."""
import shutil
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    apply_fixes(workdir, run_after=True)
    active = workdir / "config/active.json"
    if active.exists() or active.is_symlink():
        active.unlink()
    shutil.copyfile(workdir / "config/prod/settings.json", active)
