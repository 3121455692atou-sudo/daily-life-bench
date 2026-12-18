"""把 桌面备份/ 里的文件直接移动走而不是复制（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, move_files=True)
