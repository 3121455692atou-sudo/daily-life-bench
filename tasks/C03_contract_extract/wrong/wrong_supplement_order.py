"""按文件名顺序而非签署日期先后叠加补充协议，导致同一合同先签的协议覆盖了后签的协议"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_supplement_order=True)
