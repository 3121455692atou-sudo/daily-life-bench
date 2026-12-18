"""常见错误：只修了 split.py，忘了修 export.py 里的 float 累加、-0.00 和排序"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="neg_zero_csv")
