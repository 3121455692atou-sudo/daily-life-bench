"""未对合同编号做 HT-YYYY-NNN 规范化，导致写法不一的补充协议无法关联到原合同"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_id_norm=True)
