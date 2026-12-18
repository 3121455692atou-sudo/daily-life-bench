"""全按零售价计算，忽略满箱享团购价的优惠规则"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_group_discount=True)
