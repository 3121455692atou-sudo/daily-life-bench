"""按 SHA256 去重时没排除 0 字节的 .gitkeep，删掉了 6 个空目录占位文件"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, dedupe_gitkeep=True)
