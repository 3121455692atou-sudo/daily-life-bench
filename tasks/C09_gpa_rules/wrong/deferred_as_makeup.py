"""缓考当补考处理，按 60 封顶"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, deferred_as_makeup=True)
