"""跨零点夜班按零点把前后两段拆分到不同日类型计薪，违背整班归属开始日期的规则。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, split_night_midnight=True)
