"""RECURRENCE-ID 改期的那次只当成新增事件，原来那次没删"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_rid=True)
