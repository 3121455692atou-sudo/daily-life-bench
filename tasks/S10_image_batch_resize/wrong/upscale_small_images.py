"""把原本最长边 <= 800 的小图也放大到了 800"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, upscale_small=True)
