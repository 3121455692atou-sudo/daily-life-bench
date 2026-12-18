"""重复会议把 DTSTART 转成 UTC 后每周加 7 天，夏令时结束后 Tom 的午间会错了一小时"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, rrule_utc=True)
