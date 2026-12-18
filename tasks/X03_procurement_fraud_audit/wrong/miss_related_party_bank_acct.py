"""未比对采购合同收款账号与员工个人银行卡号，漏掉关联空壳账户"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_related_acct=True)
