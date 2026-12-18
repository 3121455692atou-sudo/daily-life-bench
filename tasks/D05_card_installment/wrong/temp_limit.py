"""最低还款按固定额度 + 已过期的临时额度算，漏了超限部分 100%"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, temp_limit=True)
