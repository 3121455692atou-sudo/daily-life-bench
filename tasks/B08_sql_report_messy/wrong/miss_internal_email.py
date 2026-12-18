"""只过滤了 users.is_test = 1，漏排 @internal.example.com 内部测试账号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_internal_email=True)
