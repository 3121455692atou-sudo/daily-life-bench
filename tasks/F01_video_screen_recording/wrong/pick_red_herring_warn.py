"""把页面顶部常驻红框 WARN-104 当成真实导出错误码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, pick_red_herring=True)
