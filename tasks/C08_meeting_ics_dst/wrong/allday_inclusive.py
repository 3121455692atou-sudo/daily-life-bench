"""全天事件的 DTEND 当成包含，年假多占了一天"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, allday_inclusive=True)
