"""把 >= 200 写成 > 200，漏掉了正好 200.00 元的边界订单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, strict_gt_200=True)
