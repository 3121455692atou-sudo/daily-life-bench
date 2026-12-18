"""只用 gbk 而不是 gb18030 解码文件名和文本，遇到 GB18030 独占生僻字变替换符"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, legacy_enc="gbk")
