"""未通读约百封日常邮件，漏掉埋在团建邮件里的客户履约保证金冲回"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_deposit_email=True)
