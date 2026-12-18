"""直接强制拉伸成 800x800 正方形，破坏了原图长宽比"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, stretch_square=True)
