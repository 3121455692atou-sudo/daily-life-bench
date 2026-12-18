"""以 1 fps 稀疏抽帧分析，漏掉 0.45s 装货开盖、0.40s 质检调包与连续旋转角"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, sparse_1fps=True)
