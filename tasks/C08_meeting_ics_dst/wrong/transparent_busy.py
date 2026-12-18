"""标成空闲（TRANSPARENT）的全天提醒也当成占用"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, transparent_busy=True)
