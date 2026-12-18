"""常见错误：用 float 计算并比较最大余数法的小数余数，导致精确并列被误判"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="float_remainder")
