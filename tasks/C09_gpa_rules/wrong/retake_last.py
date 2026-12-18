"""重修取最后一次，而不是最高的一次"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, retake_last=True)
