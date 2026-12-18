"""按行 splitlines 再按逗号切分，拆坏引号内换行符和千分位逗号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, split_lines_naive=True)
