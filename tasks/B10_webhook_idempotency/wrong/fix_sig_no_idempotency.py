"""常见错误：修了验签与乱序，但漏做 event_id / payment_id 幂等，重试重复入账"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="fix_sig_no_idempotency")
