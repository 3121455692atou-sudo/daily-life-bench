"""按用户说的“大概一分半”删片头字幕，而不是按换算后的时间"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, intro="guess")
