"""未递归解压历史备份中的嵌套ZIP，漏掉采购群聊里的供应商返利冲减"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_nested_zip_rebate=True)
