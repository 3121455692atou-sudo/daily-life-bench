"""租房转首套房贷的重叠当月同时扣除了住房租金和房贷利息"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, double_count_housing_overlap=True)
