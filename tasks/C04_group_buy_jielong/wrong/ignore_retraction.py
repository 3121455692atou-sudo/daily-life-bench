"""机械抓取聊天里的“加N箱”，把发错群已声明作废撤回的订单也算了进去"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_retraction=True)
