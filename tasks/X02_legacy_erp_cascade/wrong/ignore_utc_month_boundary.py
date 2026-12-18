"""修完其他问题但仍按 UTC substr(created_at_utc, 1, 7) 切月。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_exporter_tz=False)
