"""未核对银行流水逐行余额连续性，漏掉被删行的私转支出"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_bank_gap=True)
