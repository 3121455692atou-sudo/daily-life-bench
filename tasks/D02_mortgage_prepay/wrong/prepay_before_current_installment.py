"""没先正常扣划 2027 年 1 月当期本息就直接从 2026 年 12 月期末本金里扣减提前还款额"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, prepay_before_current_installment=True)
