"""凑不上的收款拆开冲了发票的一部分"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, partial=True)
