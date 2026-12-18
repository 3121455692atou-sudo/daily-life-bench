"""修了其他全部 bug，但没把 claim_due_jobs 和连接锁改成 WAL + BEGIN IMMEDIATE 原子认领"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_concurrency=False)
