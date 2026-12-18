"""按文件名顺序处理 .eml，同一 UID 只保留第一次看到的旧 SEQUENCE 版本"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, first_sequence_not_latest=True)
