"""按 (user_id, channel) 分别算首购，而不是按全历史跨渠道跨月第一笔有效支付单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_first_order=True)
