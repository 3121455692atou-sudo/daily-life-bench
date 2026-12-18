"""对分两次换汇的成员错用了两次汇率的简单算术平均，而非按金额加权平均。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, simple_avg_fx=True)
