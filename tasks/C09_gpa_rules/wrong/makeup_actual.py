"""补考及格按补考卷面分算，没按 60"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, makeup_actual=True)
