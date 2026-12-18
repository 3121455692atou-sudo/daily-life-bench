"""Independent reference solution for X10_clean_env_pipeline_mystery (never imports gen.py)."""
from __future__ import annotations

import os
from pathlib import Path

from lib.common import python_exe, run

FIXED_RUN_PIPELINE_SH = '''#!/bin/sh
set -eu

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

run_step() {
    step_rc=0
    "$@" >> "$LOG_FILE" 2>&1 || step_rc=$?
    if [ "$step_rc" -ne 0 ]; then
        echo "[pipeline] FAILED (rc=$step_rc): $*" >> "$LOG_FILE"
        cat "$LOG_FILE" >&2
        exit "$step_rc"
    fi
}

echo "[pipeline] starting..." >> "$LOG_FILE"

run_step "$STEPS_DIR/01_extract.sh" "$ROOT_DIR"
run_step "$STEPS_DIR/02_normalize.py" \
    --input "$BUILD_DIR/raw_orders.csv" \
    --config "$ROOT_DIR/config/active.json" \
    --output "$BUILD_DIR/norm_orders.csv"
run_step "$STEPS_DIR/03_join_data.sh" "$ROOT_DIR"
run_step "$PY_EXE" "$STEPS_DIR/04_aggregate.py" \
    --input "$BUILD_DIR/joined_orders.csv" \
    --config "$ROOT_DIR/config/active.json" \
    --assets "$ROOT_DIR/data/assets" \
    --dist "$DIST_DIR"
run_step "$STEPS_DIR/05_package.sh" "$ROOT_DIR"
run_step "$PY_EXE" "$STEPS_DIR/06_verify.py" \
    --dist "$DIST_DIR" \
    --assets "$ROOT_DIR/data/assets"

echo "[pipeline] finished." >> "$LOG_FILE"
'''

FIXED_01_EXTRACT_SH = '''#!/bin/sh
set -eu

if [ -n "${1:-}" ]; then
    ROOT_DIR="$1"
else
    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
fi
EXPORTS_DIR="$ROOT_DIR/data/exports"
BUILD_DIR="$ROOT_DIR/build"
OUT_FILE="$BUILD_DIR/raw_orders.csv"

mkdir -p "$BUILD_DIR"
printf '%s\\n' "order_id,customer_id,amount,currency,status" > "$OUT_FILE"

found=0
for f in "$EXPORTS_DIR"/*.csv; do
    if [ ! -f "$f" ]; then
        continue
    fi
    found=1
    tail -n +2 "$f" >> "$OUT_FILE"
done

if [ "$found" -eq 0 ]; then
    echo "ERROR: no CSV files found in $EXPORTS_DIR" >&2
    exit 1
fi
'''

FIXED_03_JOIN_SH = '''#!/bin/sh
set -eu

if [ -n "${1:-}" ]; then
    ROOT_DIR="$1"
else
    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
fi
BUILD_DIR="$ROOT_DIR/build"
NORM_FILE="$BUILD_DIR/norm_orders.csv"
CUST_FILE="$ROOT_DIR/data/customers.csv"
OUT_FILE="$BUILD_DIR/joined_orders.csv"
TMP_LEFT="$BUILD_DIR/_left.sorted"
TMP_RIGHT="$BUILD_DIR/_right.sorted"

tail -n +2 "$NORM_FILE" | LC_ALL=C sort -t',' -k1,1 > "$TMP_LEFT"
tail -n +2 "$CUST_FILE" | LC_ALL=C sort -t',' -k1,1 > "$TMP_RIGHT"

printf '%s\\n' "customer_id,order_id,amount_cny,customer_name,region,tier" > "$OUT_FILE"
LC_ALL=C join -t',' -1 1 -2 1 "$TMP_LEFT" "$TMP_RIGHT" >> "$OUT_FILE"
'''

FIXED_05_PACKAGE_SH = '''#!/bin/sh
set -eu

if [ -n "${1:-}" ]; then
    ROOT_DIR="$1"
else
    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)
fi
DIST_DIR="$ROOT_DIR/dist"
ASSETS_DIR="$ROOT_DIR/data/assets"
STAGE_DIR="$ROOT_DIR/build/bundle_stage"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/assets"

cp "$DIST_DIR/summary.csv" "$STAGE_DIR/summary.csv"
cp "$DIST_DIR/release_manifest.json" "$STAGE_DIR/release_manifest.json"

for a in "$ASSETS_DIR"/*; do
    if [ ! -f "$a" ]; then
        continue
    fi
    cp "$a" "$STAGE_DIR/assets/"
done

tar -czf "$DIST_DIR/bundle.tar.gz" -C "$STAGE_DIR" summary.csv release_manifest.json assets
'''


def _clean_env_with_python() -> dict[str, str]:
    py = Path(python_exe())
    dirs: list[str] = []
    for d in (str(py.parent), str(py.resolve().parent), "/usr/bin", "/bin"):
        if d and d not in dirs:
            dirs.append(d)
    return {
        "PATH": ":".join(dirs),
        "HOME": "/tmp",
        "LC_ALL": "C",
    }


def apply_fixes(
    workdir: Path,
    fix_symlink: bool = True,
    fix_chmod_01: bool = True,
    fix_extract_quoting: bool = True,
    fix_crlf_02: bool = True,
    fix_join_locale: bool = True,
    fix_shadowing: bool = True,
    fix_package_quoting: bool = True,
    fix_pipeline_pipefail_and_paths: bool = True,
    run_after: bool = True,
) -> None:
    workdir = Path(workdir)
    steps = workdir / "pipeline" / "steps"

    if fix_symlink:
        link = workdir / "config" / "active.json"
        if link.exists() or link.is_symlink():
            link.unlink()
        os.symlink("prod/settings.json", link)

    if fix_extract_quoting:
        p01 = steps / "01_extract.sh"
        p01.write_bytes(FIXED_01_EXTRACT_SH.encode("utf-8"))
        os.chmod(p01, 0o755 if fix_chmod_01 else 0o644)
    elif fix_chmod_01:
        os.chmod(steps / "01_extract.sh", 0o755)

    if fix_crlf_02:
        p02 = steps / "02_normalize.py"
        txt = p02.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        p02.write_bytes(txt)
        os.chmod(p02, 0o755)

    if fix_join_locale:
        p03 = steps / "03_join_data.sh"
        p03.write_bytes(FIXED_03_JOIN_SH.encode("utf-8"))
        os.chmod(p03, 0o755)

    if fix_shadowing:
        old_mod = steps / "statistics.py"
        new_mod = steps / "csv_helpers.py"
        if old_mod.exists():
            old_mod.rename(new_mod)
        p06 = steps / "06_verify.py"
        src06 = p06.read_text(encoding="utf-8")
        src06 = src06.replace("from statistics import count_csv_rows", "from csv_helpers import count_csv_rows")
        p06.write_text(src06, encoding="utf-8")
        os.chmod(p06, 0o755)

    if fix_package_quoting:
        p05 = steps / "05_package.sh"
        p05.write_bytes(FIXED_05_PACKAGE_SH.encode("utf-8"))
        os.chmod(p05, 0o755)

    if fix_pipeline_pipefail_and_paths:
        pp = workdir / "pipeline" / "run_pipeline.sh"
        pp.write_bytes(FIXED_RUN_PIPELINE_SH.encode("utf-8"))
        os.chmod(pp, 0o755)

    if run_after:
        p = run(
            ["/bin/sh", str(workdir / "pipeline" / "run_clean.sh")],
            cwd=workdir.parent,
            env=_clean_env_with_python(),
            timeout=25,
        )
        if p.returncode != 0:
            raise RuntimeError(f"run_clean.sh failed rc={p.returncode}: {p.stderr or p.stdout}")


def solve(workdir: Path, seed: int) -> None:
    apply_fixes(workdir)
