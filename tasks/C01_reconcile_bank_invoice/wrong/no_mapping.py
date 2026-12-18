"""不看付款方对照表，只认户名和发票抬头一致"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, no_mapping=True)
