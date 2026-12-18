"""常见错误：解完冲突也修了 invoice.py，可见测试全绿，但优惠券门槛按原价判断、包邮按扣券前判断."""
from __future__ import annotations

from pathlib import Path

from solve import solve_impl


def apply(workdir: Path, seed: int) -> None:
    solve_impl(workdir, fix_invoice=True, wrong_order=True)
