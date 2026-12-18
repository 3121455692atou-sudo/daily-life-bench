"""没有对 429 / 503 限流和临时错误调用 sleep_fn 重试"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_429=True)
