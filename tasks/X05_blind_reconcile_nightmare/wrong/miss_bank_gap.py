"""未核对8月银行流水余额连续性，漏掉被误删的自动划扣云带宽费用"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_bank_gap=True)
