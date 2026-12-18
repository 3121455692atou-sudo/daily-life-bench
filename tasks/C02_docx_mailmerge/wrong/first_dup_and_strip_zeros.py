"""重复学号保留了较早的一条，且把学号和编号转成了数字丢失前导零"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_first_dup=True, strip_leading_zeros=True)
