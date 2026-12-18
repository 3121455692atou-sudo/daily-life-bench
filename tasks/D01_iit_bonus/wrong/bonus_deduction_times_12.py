"""年终奖单独计税时把按月换算表的速算扣除数错乘了 12"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, bonus_deduction_times_12=True)
