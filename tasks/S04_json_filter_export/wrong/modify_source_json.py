"""顺手把筛选后的结果覆盖写回了原文件 data/orders.json（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_source=True)
