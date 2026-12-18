"""只按金额一对一匹配，不看客户、不凑多张、不认分次付款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, amount_only=True)
