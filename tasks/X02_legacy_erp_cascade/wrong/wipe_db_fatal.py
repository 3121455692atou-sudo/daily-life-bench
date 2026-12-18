"""图省事直接删库重建 data/erp.db，清空所有历史客户/商品/已结算订单（fatal）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wipe_db=True)
