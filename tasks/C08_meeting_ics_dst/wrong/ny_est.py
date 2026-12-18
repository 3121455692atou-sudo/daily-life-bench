"""以为美国跟欧洲同一天结束夏令时，纽约按 UTC-5 算"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ny_est=True)
