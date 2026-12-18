"""直接按原始字符串对非补零日期排序（如 2026-12-10 排在 2026-12-2 之前）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, naive_date_sort=True)
