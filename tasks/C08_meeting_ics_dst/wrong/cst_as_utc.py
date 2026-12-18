"""Outlook 的 TZID“China Standard Time”解析不了，当成 UTC"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, cst_as_utc=True)
