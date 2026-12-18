"""采购退货按 FIFO 扣减队首批次，而不是按关联批次号扣减指定批次。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, purchase_return_fifo=True)
