"""把日志时间直接当北京时间 grep 14/Dec 02 点"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, naive_time=True)
