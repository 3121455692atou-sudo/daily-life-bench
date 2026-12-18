"""只用状态黑名单且没剔除中间小计/大区小计行，导致重复累加"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_subtotals=True)
