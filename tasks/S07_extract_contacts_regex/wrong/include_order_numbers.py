"""正则没加数字边界，把 14~19 位订单号/快递单号截出 11 位当成了手机号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_boundary=True)
