"""忘了非独生子女赡养老人每人每月 1,500 元上限，直接按协议约定分摊额扣除"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_elder_cap=True)
