"""把还上期账单的还款当成本期的减项，直接从本期消费里扣掉"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, net_repay=True)
