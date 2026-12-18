"""把盘亏成本错误计入本月销售成本。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, loss_into_cogs=True)
