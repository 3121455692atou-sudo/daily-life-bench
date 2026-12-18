"""重定价时误看成了 1 年期 LPR 而不是 5 年期以上 LPR"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_1y_lpr=True)
