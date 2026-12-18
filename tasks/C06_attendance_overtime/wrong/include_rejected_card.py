"""未过滤补卡审批状态，把已驳回、审批中、已撤回的补卡单也合并进来。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_rejected_card=True)
