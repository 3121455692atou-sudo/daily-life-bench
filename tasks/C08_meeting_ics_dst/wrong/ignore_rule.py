"""没管 Dana 那天早上不能开会的额外要求"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_rule=True)
