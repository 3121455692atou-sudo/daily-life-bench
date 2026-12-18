"""先按 2026-11 筛日期再做红冲，漏掉 12 月初红字发票导致已冲销的 11 月原票被错报。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, filter_month_first=True)
