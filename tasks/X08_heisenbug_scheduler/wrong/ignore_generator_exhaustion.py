"""修了其他全部 bug，但 summarize_tenant_runs 仍两次遍历 iterable，传入 generator 时静默返回 0"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_metrics=False)
