"""金额排序写反成升序，而不是降序"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, sort_asc=True)
