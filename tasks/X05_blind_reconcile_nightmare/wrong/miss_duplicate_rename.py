"""未发现供应商更名后同一账号对同一唯一交付物的重复付款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_duplicate_rename=True)
