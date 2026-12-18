"""被 exporter.py 的 FIXME 注释误导，使用银行家舍入 ROUND_HALF_EVEN 而不是 ROUND_HALF_UP。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_bankers_rounding=True)
