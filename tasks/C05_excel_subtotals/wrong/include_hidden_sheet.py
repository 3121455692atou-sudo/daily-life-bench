"""未检查工作表可见状态，把隐藏的 旧版_1月草稿 也算进了 1 月"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_hidden_sheet=True)
