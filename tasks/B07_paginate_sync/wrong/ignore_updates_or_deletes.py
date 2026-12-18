"""增量同步忘记传 include_deleted=True，软删除订单在本地留下僵尸数据"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_deletes=True)
