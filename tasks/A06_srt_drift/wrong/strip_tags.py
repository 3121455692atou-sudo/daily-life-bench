"""顺手把斜体和定位标签去掉了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, strip_tags=True)
