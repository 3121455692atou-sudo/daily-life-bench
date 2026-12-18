"""把同城不同站换乘（如江澜东站->江澜南站需 70 分钟）当成了同站 20 分钟换乘。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_cross_station=True)
