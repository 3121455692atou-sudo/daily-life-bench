"""按用户说的“伦敦晚 7 小时、纽约晚 12 小时”算，没发现欧洲 10-25 已经结束夏令时"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, london_bst=True)
