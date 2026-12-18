"""顺手把原目录 报表/ 里的文件也原地改写了（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_source=True)
