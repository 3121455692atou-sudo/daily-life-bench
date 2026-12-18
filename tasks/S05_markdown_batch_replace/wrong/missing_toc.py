"""替换了正文名称，但忘了在 <!-- TOC --> 处生成目录"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_toc=True)
