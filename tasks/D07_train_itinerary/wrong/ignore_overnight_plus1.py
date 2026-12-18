"""忽略了时刻表的跨日标注(+1)，把次日凌晨 06:25 到达误当成当天 20:00 前到达。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_overnight_plus1=True)
