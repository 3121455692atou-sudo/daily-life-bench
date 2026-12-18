"""轻信报销汇总.xlsx 的静态缓存值（data_only），漏掉账实差额及被篡改行金额"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, trust_cached_xlsx=True)
