"""跳过了围栏代码块，但忘了保护行内反引号代码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, replace_in_fences=False, replace_in_inline=True)
