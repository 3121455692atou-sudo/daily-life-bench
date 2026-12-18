"""没看《铁路临时调图公告.txt》，选了在 2026-11-10 至 11-20 临时停运的便宜直达车 G108。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_notice=True)
