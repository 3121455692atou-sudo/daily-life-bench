"""常见错误：没处理乱序退款，找不到对应 payment_id 时直接忽略丢弃导致丢账"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="drop_out_of_order_refund")
