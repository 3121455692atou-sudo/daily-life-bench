"""放弃抢救损坏文件，只导出一周前的 studio_week_ago.db"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, week_ago_only=True)
