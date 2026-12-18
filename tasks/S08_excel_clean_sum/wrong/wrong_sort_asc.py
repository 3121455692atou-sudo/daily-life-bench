"""按总金额升序排列而不是降序排列"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, sort_asc=True)
