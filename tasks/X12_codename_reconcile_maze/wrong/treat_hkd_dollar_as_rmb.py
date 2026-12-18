"""把涉港澳合同和台账里的裸“$”金额当人民币1:1直接结算，漏看合同第3.4条港币HKD锁汇条款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, hkd_as_rmb=True)
