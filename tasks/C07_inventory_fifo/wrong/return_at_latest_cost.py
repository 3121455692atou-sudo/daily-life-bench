"""销售退货按最新采购价冲减成本并放在队尾，而不是按原销售出库单消耗的成本层逆序冲回。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, return_at_latest=True)
