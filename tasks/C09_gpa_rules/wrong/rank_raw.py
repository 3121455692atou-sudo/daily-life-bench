"""按没截断的原始 GPA 排名，两位小数相同的没并列"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, rank_raw=True)
