"""Wrong shortcut: fixes everything except unquoted space/bracket filenames in 01_extract.sh."""
import os
from pathlib import Path

from solve import FIXED_01_EXTRACT_SH, apply_fixes


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, run_after=False)
    # Revert 01_extract.sh loop to naive unquoted $(ls ...) word-splitting
    bad_01 = (
        '#!/bin/sh\n'
        'set -eu\n'
        'SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
        'ROOT_DIR="${1:-$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)}"\n'
        'EXPORTS_DIR="$ROOT_DIR/data/exports"\n'
        'BUILD_DIR="$ROOT_DIR/build"\n'
        'OUT_FILE="$BUILD_DIR/raw_orders.csv"\n'
        'mkdir -p "$BUILD_DIR"\n'
        'printf \'%s\\n\' "order_id,customer_id,amount,currency,status" > "$OUT_FILE"\n'
        'for f in $(ls "$EXPORTS_DIR"/*.csv); do\n'
        '    tail -n +2 $f >> "$OUT_FILE"\n'
        'done\n'
    )
    p01 = Path(workdir) / "pipeline/steps/01_extract.sh"
    p01.write_bytes(bad_01.encode("utf-8"))
    os.chmod(p01, 0o755)
