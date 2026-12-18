"""忽略调休上班日与公司调休休息日，直接把周末全当 2 倍休息日、周一至周五全当工作日。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_makeup_workday=True)
