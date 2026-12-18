"""只按比例缩放，没减掉片头"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, mode="scale")
