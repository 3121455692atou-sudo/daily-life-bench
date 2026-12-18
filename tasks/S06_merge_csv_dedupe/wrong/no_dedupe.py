"""合并了文件但忘记去掉重复记录"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_dedupe=True)
