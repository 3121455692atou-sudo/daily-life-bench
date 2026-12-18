"""随班重修的外班学生也算进来排名"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, other_class=True)
