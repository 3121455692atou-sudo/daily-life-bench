"""没先从总表扣掉主卧空调分表电量就直接分摊公用电费，导致重复收费"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_submeter_deduct=True)
