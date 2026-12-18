"""直接按子串 ERROR/WARN 统计（类似 grep -c ERROR），把 INFO/WARN 正文里提到 ERROR 的行误算进去"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, substring_count=True)
