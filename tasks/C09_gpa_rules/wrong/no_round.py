"""成绩小数不取整直接查表，59.5 当不及格、84.5 落到 82-84 档"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_round=True)
