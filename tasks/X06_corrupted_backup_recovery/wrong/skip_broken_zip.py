"""zipfile 报 BadZipFile 就跳过 extra_orders.zip，丢失 2 个补录 CSV 中的 6 条新增及 1 条更新"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_broken_zip=True)
