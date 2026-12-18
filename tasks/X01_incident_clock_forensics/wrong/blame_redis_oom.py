"""轻信小张和 canary 的 OOM 刷屏，归因为 redis_oom。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, blame_redis_oom=True)
