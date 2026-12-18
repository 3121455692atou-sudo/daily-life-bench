"""直接覆盖修改了原文件 项目手册.md（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_orig=True)
