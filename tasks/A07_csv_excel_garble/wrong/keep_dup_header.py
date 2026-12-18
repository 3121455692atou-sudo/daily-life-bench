"""只跳过了第一行表头，忘了去掉第二段拼接带进来的重复表头"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_dup_header=True)
