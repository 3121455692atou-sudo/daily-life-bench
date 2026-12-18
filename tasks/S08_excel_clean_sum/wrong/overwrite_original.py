"""直接覆盖写入了原始的 本月报销明细.xlsx（闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_original=True)
