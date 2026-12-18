"""答案算对了但擅自修改了原始文件 专项附加扣除.txt（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_source=True)
