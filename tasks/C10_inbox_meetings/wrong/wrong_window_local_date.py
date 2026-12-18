"""按 .ics 当地日期而非换算后的北京日期过滤下周窗口，错判跨日边界会议"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_window_local_date=True)
