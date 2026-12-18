"""漏掉合并子公司重复请款（同一交付物哈希/工单批号）以及5月银行电子回单PNG里漏记的30%预付款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_dup_and_prepay=True)
