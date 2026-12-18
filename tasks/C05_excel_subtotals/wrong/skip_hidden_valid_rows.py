"""盲目跳过所有 Excel 隐藏行，把因筛选被折叠隐藏的有效正常订单也漏掉了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_hidden_valid_rows=True)
