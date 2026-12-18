"""修了其他全部 bug，但漏掉 estimate_quick_margin 污染线程全局 decimal.getcontext() 的精度泄漏"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_decimal_leak=False)
