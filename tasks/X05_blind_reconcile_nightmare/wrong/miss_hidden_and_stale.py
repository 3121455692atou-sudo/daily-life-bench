"""直接信任 Excel 缓存值且忽略隐藏工作表 已确认调整说明"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_cached_no_hidden=True)
