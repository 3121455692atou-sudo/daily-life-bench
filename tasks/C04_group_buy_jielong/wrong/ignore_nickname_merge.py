"""忽略群成员改昵称系统通知，把改名前后的订单拆成两行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_nickname_merge=True)
