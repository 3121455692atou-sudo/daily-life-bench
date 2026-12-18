"""只看中途配置修改截图，答了后来被改回默认值的误导参数"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, pick_reverted=True)
