"""只看合同首页总价未翻到第3页，漏掉6%含增值税条款价税分离"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_vat_contract=True)
