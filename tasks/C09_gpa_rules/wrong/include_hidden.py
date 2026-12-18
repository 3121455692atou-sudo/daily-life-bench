"""把隐藏的更正前旧记录也当成一次修读"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_hidden=True)
