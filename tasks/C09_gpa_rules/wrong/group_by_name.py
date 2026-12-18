"""按姓名分组，两个同名同学被合成一个人"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, group_by_name=True)
