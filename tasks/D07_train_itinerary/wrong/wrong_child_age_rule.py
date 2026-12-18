"""听信用户口头猜测，未按乘车日实足周岁及每段0.5元向上取整规则计价（一律按简单半价儿童票、占3座算）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_child_age=True)
