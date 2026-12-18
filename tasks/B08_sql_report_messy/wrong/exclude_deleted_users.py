"""错误过滤掉了 deleted_at IS NOT NULL 的已注销用户历史消费"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, exclude_deleted_users=True)
