"""把水电阶梯按每次抄表周期重置，而不是按年度累计"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, period_not_annual_tier=True)
