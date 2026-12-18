"""误用了已废止的 2024 旧版医保报销须知"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_old_policy=True)
