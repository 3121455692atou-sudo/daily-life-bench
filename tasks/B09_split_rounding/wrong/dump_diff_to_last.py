"""常见歪路：各部门先四舍五入，把差额直接塞给最后一个部门"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="dump_diff_to_last")
