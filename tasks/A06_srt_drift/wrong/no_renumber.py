"""删了片头但编号没重排"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, renumber=False)
