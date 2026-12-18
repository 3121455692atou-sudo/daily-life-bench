"""只看最后一版 #接龙，忽略接龙之后的改单、代买、+1、退单、改昵称与缺货替换"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, last_jielong_only=True)
