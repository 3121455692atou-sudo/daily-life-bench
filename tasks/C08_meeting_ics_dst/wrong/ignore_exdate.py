"""展开 RRULE 时没去掉 EXDATE 删掉的那一次"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_exdate=True)
