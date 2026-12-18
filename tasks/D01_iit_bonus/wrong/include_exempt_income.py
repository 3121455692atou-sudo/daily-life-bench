"""把免税国债利息和非综合所得（偶然所得及代扣税）错并入年度汇算"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_exempt_income=True)
