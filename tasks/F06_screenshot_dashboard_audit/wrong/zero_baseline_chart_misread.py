"""忽视左 Y 轴截断非零起点（按 0 基线柱高比例估读），同时把柱状图最高日错当成折线图转化率最高日。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, zero_baseline=True, confuse_bar_peak=True)
