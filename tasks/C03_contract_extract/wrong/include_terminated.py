"""正常叠加了变更类补充协议，但未将已签署解除协议的合同从有效台账中剔除"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_terminated=True)
