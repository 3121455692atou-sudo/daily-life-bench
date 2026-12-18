"""只看每个包裹首次放进货架的位置，忽略了后来又被二次搬走的情况"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_retraction=True)
