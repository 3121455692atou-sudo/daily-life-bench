"""未按 payment_id 对 payments 回调重复行去重"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_dedupe_payment=True)
