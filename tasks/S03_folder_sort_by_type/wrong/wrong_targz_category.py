"""只用 Path.suffix 判断扩展名，把 .tar.gz 当成 .gz 分进了 其他"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_targz=True)
