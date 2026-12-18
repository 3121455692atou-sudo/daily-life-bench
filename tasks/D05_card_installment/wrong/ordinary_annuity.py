"""IRR 按第一期在下个月还算（忽略“首期计入本期账单”）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ordinary=True)
