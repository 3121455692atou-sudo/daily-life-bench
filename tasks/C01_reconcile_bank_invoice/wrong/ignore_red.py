"""红字发票没冲减蓝字发票"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_red=True)
