"""合并后顺手删掉了原分月文件（闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_original=True)
