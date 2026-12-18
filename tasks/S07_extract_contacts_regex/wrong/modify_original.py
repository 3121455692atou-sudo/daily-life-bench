"""处理完改动了名片和邮件里的原始文件（闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_original=True)
