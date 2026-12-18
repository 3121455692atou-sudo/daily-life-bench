"""无脑全局替换，把围栏代码块和行内代码里的旧名字也改坏了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, replace_in_fences=True, replace_in_inline=True)
