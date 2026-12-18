"""按 GBK 解码并忽略错误，生僻字丢了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, codec="gbk", decode_errors="replace")
