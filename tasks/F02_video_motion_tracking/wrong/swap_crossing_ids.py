"""封箱变同款纸箱后在交叉换位时认混了两个包裹编号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, swap_crossing=True)
