"""公共选修课没按每学年 4 学分封顶"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_cap=True)
