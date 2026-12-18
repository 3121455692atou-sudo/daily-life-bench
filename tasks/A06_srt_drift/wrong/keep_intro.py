"""片头字幕没删，负时间钳到 0"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, intro="keep")
