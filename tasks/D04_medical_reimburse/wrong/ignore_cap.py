"""忘了基本医保年度统筹封顶线截断"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_cap=True)
