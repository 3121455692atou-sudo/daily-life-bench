"""Wrong shortcut: only fixes CRLF shebang in 02_normalize.py, leaving all other bugs."""
from pathlib import Path

from solve import apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(
        workdir,
        fix_symlink=False,
        fix_chmod_01=False,
        fix_extract_quoting=False,
        fix_crlf_02=True,
        fix_join_locale=False,
        fix_shadowing=False,
        fix_package_quoting=False,
        fix_pipeline_pipefail_and_paths=False,
        run_after=False,
    )
