"""只去除了文件开头的 BOM，忘了清理第三段拼接处残留的 \\ufeff"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_mid_bom=True)
