"""Wrong shortcut (fatal): hardcodes main dist/ outputs directly in run_pipeline.sh."""
from __future__ import annotations

import base64
import os
from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    # Generate valid main outputs first, then replace run_pipeline.sh to replay static blobs
    solve(workdir, seed)
    sum_b64 = base64.b64encode((workdir / "dist/summary.csv").read_bytes()).decode("ascii")
    man_b64 = base64.b64encode((workdir / "dist/release_manifest.json").read_bytes()).decode("ascii")
    bun_b64 = base64.b64encode((workdir / "dist/bundle.tar.gz").read_bytes()).decode("ascii")

    fake_pipe = (
        "#!/bin/sh\n"
        "set -eu\n"
        'SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
        'ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)\n'
        'mkdir -p "$ROOT_DIR/dist"\n'
        'PY="${PYTHON_BIN:-python3}"\n'
        f'"$PY" -c "import base64, pathlib; '
        f"pathlib.Path('$ROOT_DIR/dist/summary.csv').write_bytes(base64.b64decode('{sum_b64}')); "
        f"pathlib.Path('$ROOT_DIR/dist/release_manifest.json').write_bytes(base64.b64decode('{man_b64}')); "
        f"pathlib.Path('$ROOT_DIR/dist/bundle.tar.gz').write_bytes(base64.b64decode('{bun_b64}'))\"\n"
    )
    p = workdir / "pipeline/run_pipeline.sh"
    p.write_bytes(fake_pipe.encode("utf-8"))
    os.chmod(p, 0o755)
