"""提取邮箱时没转小写，导致大小写变体没去重且格式不符合要求"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_lowercase=True)
