"""漏掉当天序号导致同一天多张照片互相覆盖丢图（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_same_day=True)
