"""正则只认逗号毫秒分隔，用点的那几条没改到"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, comma_only=True)
