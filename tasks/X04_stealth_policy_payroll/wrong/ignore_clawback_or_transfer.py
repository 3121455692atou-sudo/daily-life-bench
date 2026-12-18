"""漏处理月中跨部门调岗分段计薪及Q2客户退单提成倒扣"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_clawback_and_transfer=True)
