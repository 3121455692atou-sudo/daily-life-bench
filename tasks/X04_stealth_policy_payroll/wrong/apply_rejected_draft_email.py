"""漏看周会纪要里的否决决议，误把未获批的11月优化方案草案套用到算薪"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, apply_rejected_draft=True)
