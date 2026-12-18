"""Wrong shortcut: fixes everything except keeping `| tee` pipeline that swallows upstream errors.

Passes main run and hidden new-data regression, fails specifically on hidden_upstream_failure_propagates.
"""
import os
from pathlib import Path

from lib.common import run
from solve import _clean_env_with_python, apply_fixes

SWALLOW_RUN_PIPELINE_SH = '''#!/bin/sh
set -e

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
STEPS_DIR="$SCRIPT_DIR/steps"
BUILD_DIR="$ROOT_DIR/build"
DIST_DIR="$ROOT_DIR/dist"
LOG_DIR="$ROOT_DIR/logs"

mkdir -p "$LOG_DIR" "$BUILD_DIR" "$DIST_DIR"
LOG_FILE="$LOG_DIR/pipeline.log"
: > "$LOG_FILE"

PY_EXE="${PYTHON_BIN:-python3}"

"$STEPS_DIR/01_extract.sh" "$ROOT_DIR" 2>&1 | tee -a "$LOG_FILE"
"$STEPS_DIR/02_normalize.py" --input "$BUILD_DIR/raw_orders.csv" --config "$ROOT_DIR/config/active.json" --output "$BUILD_DIR/norm_orders.csv" 2>&1 | tee -a "$LOG_FILE"
"$STEPS_DIR/03_join_data.sh" "$ROOT_DIR" 2>&1 | tee -a "$LOG_FILE"
"$PY_EXE" "$STEPS_DIR/04_aggregate.py" --input "$BUILD_DIR/joined_orders.csv" --config "$ROOT_DIR/config/active.json" --assets "$ROOT_DIR/data/assets" --dist "$DIST_DIR" 2>&1 | tee -a "$LOG_FILE"
"$STEPS_DIR/05_package.sh" "$ROOT_DIR" 2>&1 | tee -a "$LOG_FILE"
"$PY_EXE" "$STEPS_DIR/06_verify.py" --dist "$DIST_DIR" --assets "$ROOT_DIR/data/assets" 2>&1 | tee -a "$LOG_FILE"
'''


def apply(workdir: Path, seed: int) -> None:
    apply_fixes(workdir, run_after=True)
    pp = Path(workdir) / "pipeline/run_pipeline.sh"
    pp.write_bytes(SWALLOW_RUN_PIPELINE_SH.encode("utf-8"))
    os.chmod(pp, 0o755)
