"""增量同步把水位线加 1 秒防止重复，导致同秒后来的订单漏单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, naive_same_second=True)
