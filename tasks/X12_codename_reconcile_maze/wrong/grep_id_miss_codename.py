"""只按 P01..P10 编号全局检索，漏掉周会纪要里仅用内部绰号（如“雪松”）拍板砍掉二期的结算核减"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_codename=True)
