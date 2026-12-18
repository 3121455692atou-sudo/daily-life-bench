"""从替换前的原标题提取目录，导致目录里残留旧产品名"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, toc_uses_old_name=True)
