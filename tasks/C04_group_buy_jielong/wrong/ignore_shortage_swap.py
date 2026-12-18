"""忽略团长临时缺货替换公告（既没把停发品种换过去，也没触发替补品种达标）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_shortage_swap=True)
