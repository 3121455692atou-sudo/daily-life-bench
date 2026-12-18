"""用固定夏令时时差（伦敦 +1、纽约 -4）换算，忽略欧洲 10-25 与美国 11-01 夏令时切换"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_dst_offset=True)
