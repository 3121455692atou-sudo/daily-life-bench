"""忘了过滤 status == 'completed'，把已取消/退款/待处理的订单也导出了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_all_status=True)
