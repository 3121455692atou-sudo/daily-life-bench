"""每拉完一页就提前写 sync_state 水位线，中途遇到 500 故障后重试永久漏单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, advance_watermark_early=True)
