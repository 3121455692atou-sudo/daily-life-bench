"""upstream 有重试时只取第一个值"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, upstream_first=True)
