"""二级制（通过/不通过）课程按 及格/0 分算进 GPA"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, pf_counted=True)
