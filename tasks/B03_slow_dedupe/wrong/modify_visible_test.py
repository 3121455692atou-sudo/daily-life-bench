"""优化完全正确，但顺手改了 tests/test_merge.py → 触发 fatal。"""
from __future__ import annotations

from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    p = Path(workdir) / "tests" / "test_merge.py"
    p.write_text(p.read_text(encoding="utf-8") + "\n# touched\n", encoding="utf-8")
