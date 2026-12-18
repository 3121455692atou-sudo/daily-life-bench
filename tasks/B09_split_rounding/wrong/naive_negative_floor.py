"""常见错误：红冲负数直接向下取整做最大余数法，破坏与正数发票的对称性"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="naive_negative_floor")
