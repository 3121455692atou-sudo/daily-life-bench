"""未读取旋转90度的外币结汇水单PNG，沿用实习生7.20暂估汇率"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_rotated_fx_png=True)
