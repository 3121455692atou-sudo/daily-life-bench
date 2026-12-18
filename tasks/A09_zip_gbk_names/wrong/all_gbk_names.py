"""无视 UTF-8 标志位（flag_bits & 0x800），把所有条目文件名强行按 GB18030 解码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_utf8_flag=True)
