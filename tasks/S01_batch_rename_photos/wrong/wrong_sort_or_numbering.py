"""全相册全局连续编号，而不是每天重新从 001 开始编"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, global_numbering=True)
