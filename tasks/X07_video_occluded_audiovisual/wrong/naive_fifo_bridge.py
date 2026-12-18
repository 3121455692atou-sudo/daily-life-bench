"""忽略天桥下的交叉换道（1->2/2->1）与桥下快慢超车，按入桥先后顺序直接 FIFO 对应出桥包裹"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, naive_fifo_bridge=True)
