"""照用户的想法：只对没还的那部分按一个月算利息"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, remainder_interest=True)
