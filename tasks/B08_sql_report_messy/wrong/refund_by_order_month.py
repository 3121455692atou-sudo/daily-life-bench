"""把退款冲减在原订单支付月而非退款发生月，且丢失纯退款月行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, refund_by_order_month=True)
