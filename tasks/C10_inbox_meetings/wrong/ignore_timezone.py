"""忽略 .ics 中的 TZID 和 Z（UTC），直接把事件本地时间当成北京时间"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_timezone=True)
