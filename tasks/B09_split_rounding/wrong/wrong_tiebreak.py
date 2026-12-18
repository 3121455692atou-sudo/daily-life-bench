"""常见错误：余数并列时直接按部门编码排序，漏了权重大的优先"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="wrong_tiebreak")
