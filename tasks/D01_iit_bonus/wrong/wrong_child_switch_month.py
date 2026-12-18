"""孩子满 3 周岁当月同时重复享受了婴幼儿照护和子女教育"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_child_switch_month=True)
