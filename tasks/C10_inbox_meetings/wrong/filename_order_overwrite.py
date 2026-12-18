"""不看 SEQUENCE 和邮件时间，直接按 .eml 文件名顺序后盖前"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, filename_order_overwrite=True)
