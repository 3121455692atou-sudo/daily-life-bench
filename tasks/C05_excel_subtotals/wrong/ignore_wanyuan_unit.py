"""忽略部分月份表头的“万元”单位，未乘 10000 直接按元汇总"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_wanyuan=True)
