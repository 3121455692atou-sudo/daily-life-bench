"""整理时顺手把原文件 导出/客户名单.csv 覆写改掉了（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, overwrite_source=True)
