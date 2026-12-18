"""去重了但没按 (日期, 流水号) 排序"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_sort=True)
