"""只看了备案查询无记录就对异地急诊住院也下调了报销比例，忽略急诊证明免备案条款"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, penalize_emergency_out_of_town=True)
