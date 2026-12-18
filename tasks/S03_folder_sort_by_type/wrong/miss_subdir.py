"""只扫描了 桌面备份/ 根目录，忘了扫描子目录里的文件"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_subdirs=True)
