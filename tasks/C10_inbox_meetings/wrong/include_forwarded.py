"""把他人转发仅供知悉、明确写明无需参加的会议也算进了日程"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_forwarded=True)
