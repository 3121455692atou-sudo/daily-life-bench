"""直接按原文件名复制到目标分类目录，覆盖掉子目录里的同名文件（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_dups=True)
