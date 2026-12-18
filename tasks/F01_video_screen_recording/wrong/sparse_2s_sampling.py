"""按每 2 秒抽一帧（fps=0.5）做稀疏采样，彻底漏掉 0.35s 报错弹窗与 0.5s FATAL 滚屏行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, sparse_2s=True)
