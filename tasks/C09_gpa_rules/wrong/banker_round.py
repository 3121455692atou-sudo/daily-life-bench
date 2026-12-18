"""成绩小数用 Python round()（银行家舍入），84.5 变 84"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, banker_round=True)
