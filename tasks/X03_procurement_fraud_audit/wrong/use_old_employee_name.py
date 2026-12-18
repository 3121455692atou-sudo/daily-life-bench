"""查出了关联银行卡号但漏读IT更名邮件，填报了年初花名册里的旧姓名"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_old_emp_name=True)
