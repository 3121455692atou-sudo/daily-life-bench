"""忽略了同一自然年内第二次及以上住院起付线减半的条款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_second_hosp_discount=True)
