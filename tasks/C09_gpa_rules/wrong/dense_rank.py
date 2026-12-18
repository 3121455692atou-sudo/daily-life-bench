"""并列以后下一名不跳号（1,2,2,3）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, dense_rank=True)
