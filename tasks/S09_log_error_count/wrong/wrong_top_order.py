"""Top 5 按出现次数升序而不是降序排列"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_top_order=True)
