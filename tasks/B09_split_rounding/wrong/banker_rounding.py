"""常见错误：价税分离用 Python 默认 round() / ROUND_HALF_EVEN 银行家舍入"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="banker_rounding")
