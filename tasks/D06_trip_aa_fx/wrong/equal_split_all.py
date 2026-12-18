"""把部分参与项目和按人晚数加权的酒店住宿全部错误地按 6 人均摊。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, equal_split_all=True)
