"""稀疏截帧或未矫正倾斜面单导致漏掉快速包裹编号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, sparse_miss_id=True)
