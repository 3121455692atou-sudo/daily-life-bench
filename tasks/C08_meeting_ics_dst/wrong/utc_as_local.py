"""看到 X-WR-TIMEZONE:America/New_York，把 Dana 日历里带 Z 的时间当成纽约当地时间"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, utc_as_local=True)
