"""漏掉了心斋桥采购的信用卡部分退税/退款冲减记录。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_refund=True)
