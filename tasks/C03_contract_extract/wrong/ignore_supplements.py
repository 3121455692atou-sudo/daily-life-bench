"""完全忽略 补充协议/ 目录，只读了 合同/ 目录里的原始合同"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_supplements=True)
