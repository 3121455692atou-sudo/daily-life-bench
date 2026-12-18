"""原地把缩放后的图覆盖写回 原图/ 目录（闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_originals=True)
