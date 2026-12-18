"""退款没冲回原收款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_refund=True)
