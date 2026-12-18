"""没有剔除 2025 年 12 月跨年旧单据和已红冲退费作废的单据"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_last_year_or_refunded=True)
