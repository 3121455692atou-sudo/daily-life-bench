"""RRULE 没管 COUNT，已经结课的雅思课还当成每周都有"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_count=True)
