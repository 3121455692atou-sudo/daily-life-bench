"""统计 payment_gw 时漏过滤 MCH_SANDBOX_REPLAY 灰度回放模拟订单。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_canary=True)
