"""常见错误：完美解决了全部文本冲突并跑通了全部可见测试，但忘了修 git 未报冲突的 shop/invoice.py 语义冲突."""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, fix_invoice=False, wrong_order=False)
