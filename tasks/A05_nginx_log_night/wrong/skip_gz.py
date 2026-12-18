"""只看没压缩的日志，漏了 .gz 里的前半小时"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_gz=True)
