"""按类别汇总对了，但漏掉了最后一行合计"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, missing_total=True)
