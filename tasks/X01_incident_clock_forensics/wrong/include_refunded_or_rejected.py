"""没排除已冲正退款/人工退款的订单，且把 DUPLICATE_REJECTED 也当成扣款。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_refunds=True, count_rejected=True)
