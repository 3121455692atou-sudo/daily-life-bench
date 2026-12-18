"""漏掉转盘质检位中途 0.40s 二次开盖调包，仅按装货口首次装入物品统计"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_swap=True)
