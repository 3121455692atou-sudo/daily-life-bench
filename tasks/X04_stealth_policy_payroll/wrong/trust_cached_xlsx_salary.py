"""轻信薪资台账_11月底稿.xlsx 现行标准月薪列的过期缓存值，未按公式 E+F 重算"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, trust_cached_salary=True)
