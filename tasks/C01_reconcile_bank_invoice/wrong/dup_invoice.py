"""发票清单里导出两遍的发票没去重"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_dup_inv=True)
