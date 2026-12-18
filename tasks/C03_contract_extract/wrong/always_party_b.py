"""一律把乙方当作对方单位，没处理我方（星海智联科技有限公司）作为乙方的合同"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, always_party_b=True)
