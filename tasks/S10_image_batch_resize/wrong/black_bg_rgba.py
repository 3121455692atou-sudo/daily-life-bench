"""透明 PNG 直接 convert('RGB') 而不是铺白色底，透明区域变成了纯黑"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, black_bg_rgba=True)
