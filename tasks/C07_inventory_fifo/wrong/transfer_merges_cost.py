"""仓间调拨把跨多层的调出批次合并成单一加权均价层，丢掉原始成本层顺序。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, transfer_merges_cost=True)
