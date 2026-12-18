"""只累加纯数值单元格，跳过存成文本/带货币符号/全角数字的金额单元格"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, drop_text_amounts=True)
