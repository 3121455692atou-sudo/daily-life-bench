"""按交易日而不是记账日划账单周期（账单日前一天的、外币晚记账的都分错）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, trade_date=True)
