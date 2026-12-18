"""误用了已废止的 2024 旧电价截图而不是 2026 现行电价通知"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_old_tariff=True)
