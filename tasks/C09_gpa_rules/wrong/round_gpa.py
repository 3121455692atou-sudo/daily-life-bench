"""GPA 四舍五入到两位，而不是截断"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, round_gpa=True)
