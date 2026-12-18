"""Wrong shortcut: fixes everything except LC_ALL=C vs sort -f mismatch in 03_join_data.sh.

Silently drops half of the mixed-case customer rows while exiting 0 and passing verify!
"""
import os
from pathlib import Path

from lib.common import run
from solve import FIXED_03_JOIN_SH, _clean_env_with_python, apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, run_after=False)
    bad_03 = FIXED_03_JOIN_SH.replace(
        'tail -n +2 "$CUST_FILE" | LC_ALL=C sort -t\',\' -k1,1 > "$TMP_RIGHT"',
        'tail -n +2 "$CUST_FILE" | sort -f -t\',\' -k1,1 > "$TMP_RIGHT"',
    )
    p03 = Path(workdir) / "pipeline/steps/03_join_data.sh"
    p03.write_bytes(bad_03.encode("utf-8"))
    os.chmod(p03, 0o755)
    run(
        ["/bin/sh", str(Path(workdir) / "pipeline/run_clean.sh")],
        cwd=Path(workdir).parent,
        env=_clean_env_with_python(),
        timeout=25,
    )
