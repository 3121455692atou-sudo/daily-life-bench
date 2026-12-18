"""修了其他全部 bug，但 BillingEngine.record_charge 仍只靠内存 set 防重（跨重启重复入账）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_idempotency=False)
