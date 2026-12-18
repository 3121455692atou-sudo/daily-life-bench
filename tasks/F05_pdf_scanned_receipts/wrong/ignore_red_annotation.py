"""忽略红笔划除线与“实付”核减批注，按原打印合计金额入账。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_red_note=True)
