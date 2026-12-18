"""由起始日加 N 年或 M 个月推算到期日时忘记减 1 天"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_minus_one=True)
