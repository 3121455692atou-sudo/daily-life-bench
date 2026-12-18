"""免修课程的认定分算进了 GPA"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_exempt=True)
