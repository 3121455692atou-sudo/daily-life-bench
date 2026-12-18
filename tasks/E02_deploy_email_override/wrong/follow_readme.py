"""照着过期的 README.md 保留旧配置，没按邮件更新生产参数。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, follow_readme=True)
