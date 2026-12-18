"""未过滤状态为“作废/已作废/测试/测试单”的无效行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_void_rows=True)
