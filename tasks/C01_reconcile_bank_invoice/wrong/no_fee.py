"""境外汇款没把中间行手续费加回去"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_fee=True)
