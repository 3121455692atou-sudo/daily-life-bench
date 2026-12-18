"""忘了剥掉老系统导出自带的 =\"...\" 包装符号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_excel_wrap=True)
