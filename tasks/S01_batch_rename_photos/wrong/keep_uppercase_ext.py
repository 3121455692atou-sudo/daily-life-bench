"""忘了把 .JPG / .PNG 扩展名统一改成小写"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_ext_case=True)
