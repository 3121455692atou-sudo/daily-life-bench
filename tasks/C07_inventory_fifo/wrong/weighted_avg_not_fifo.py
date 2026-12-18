"""用移动加权平均代替先进先出（FIFO）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, weighted_avg=True)
