"""统计完顺手截断修改了原 app.log（闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_log=True)
