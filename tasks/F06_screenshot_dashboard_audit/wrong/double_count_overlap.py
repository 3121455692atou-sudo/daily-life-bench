"""两张滚动长截图直接相加，没有按订单号去重中间重叠的 3 条订单。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, double_count_overlap=True)
