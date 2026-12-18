"""用连续等额本息封闭公式一步估算总利息，未按合同逐期四舍五入到分并末期轧差"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, formula_no_cent_rounding=True)
