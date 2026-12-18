"""把所有解压出的文件（含 png 和 pdf）都当成文本做转码，破坏二进制文件（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, corrupt_binary=True)
