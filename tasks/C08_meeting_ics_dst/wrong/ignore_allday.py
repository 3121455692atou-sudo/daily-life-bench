"""跳过了全天事件（没有时间的 VALUE=DATE），漏了年假"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_allday=True)
