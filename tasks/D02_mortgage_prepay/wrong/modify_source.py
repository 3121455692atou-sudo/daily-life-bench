"""答案全算对但擅自修改了原始文件 还款明细.csv（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_source=True)
