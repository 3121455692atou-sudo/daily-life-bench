"""按 <module>: <message> 整体统计，而不是按 <message> 统计报错信息"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, group_by_module_msg=True)
