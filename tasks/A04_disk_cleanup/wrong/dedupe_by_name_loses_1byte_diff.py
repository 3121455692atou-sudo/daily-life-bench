"""按 (文件名, 文件大小) 去重而不是全文件内容哈希，误删差 1 字节的同名文件 -> fatal"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, dedupe_by_name_size=True)
