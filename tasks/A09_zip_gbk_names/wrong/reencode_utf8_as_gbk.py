"""假设所有 txt/csv 都是 GB18030，把原本 UTF-8 和 UTF-16LE 的文本二次转乱"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, force_gbk_text=True)
