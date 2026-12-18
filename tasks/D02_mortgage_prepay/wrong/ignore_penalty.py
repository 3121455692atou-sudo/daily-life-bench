"""忘了计算并扣除提前还款违约金"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_penalty=True)
