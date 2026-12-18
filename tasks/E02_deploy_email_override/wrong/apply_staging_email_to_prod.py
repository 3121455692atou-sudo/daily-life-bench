"""误把最新一封仅限 staging 预发环境的邮件参数套进了 production.json。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, apply_staging_to_prod=True)
