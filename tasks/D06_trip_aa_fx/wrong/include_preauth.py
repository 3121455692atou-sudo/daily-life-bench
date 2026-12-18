"""把信用卡账单里已撤销的 30,000 日元酒店押金预授权也错算进了公账。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_preauth=True)
