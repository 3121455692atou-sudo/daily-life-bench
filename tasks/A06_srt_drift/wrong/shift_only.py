"""只按第一句的差值整体平移（用户自己的猜测）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, mode="shift")
