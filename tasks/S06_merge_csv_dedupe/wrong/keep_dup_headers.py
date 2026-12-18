"""简单拼接 CSV，保留了后续文件的重复表头"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_dup_headers=True)
