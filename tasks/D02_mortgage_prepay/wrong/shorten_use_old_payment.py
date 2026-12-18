"""缩短期限方案误用 2026 年重定价前的旧月供（而非 2027 年 1 月重定价后的新月供）作为参考月供"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, shorten_use_old_payment=True)
