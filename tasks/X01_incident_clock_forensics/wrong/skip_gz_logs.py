"""只看未压缩的 .log 文件，跳过 .gz 轮转日志。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_gz=True)
