"""漏掉即将于 2027 年 1 月 1 日触发的新 LPR 重定价，继续沿用 2026 年旧利率"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_upcoming_reprice=True)
