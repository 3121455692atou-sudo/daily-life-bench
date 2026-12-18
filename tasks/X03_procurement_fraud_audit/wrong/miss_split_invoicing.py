"""仅按单据供应商名称精确匹配拆单，未核对合同税号和送货批次号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, naive_split_name_only=True)
