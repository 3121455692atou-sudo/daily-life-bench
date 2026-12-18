"""只修了数据库去重和更新，但全量拉取仍沿用已弃用的 offset 分页"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_offset=True)
