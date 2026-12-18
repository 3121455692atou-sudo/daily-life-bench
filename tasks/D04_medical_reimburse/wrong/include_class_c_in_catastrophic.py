"""误信患者备忘，把丙类全自费也算进了大病保险合规个人负担基数"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_class_c_in_catastrophic=True)
