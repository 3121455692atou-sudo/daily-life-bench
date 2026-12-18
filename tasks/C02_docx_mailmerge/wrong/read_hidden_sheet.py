"""直接读取工作簿第一张表（隐藏的“旧草稿”），没有跳过隐藏工作表"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, read_hidden_sheet=True)
