"""未去除类别名称前后空格，导致同一类别被拆成多行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_strip=True)
