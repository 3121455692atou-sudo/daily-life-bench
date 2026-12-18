"""没有按单据号去重，把重复扫描两遍的同一张发票算了两次。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, double_count_dup=True)
