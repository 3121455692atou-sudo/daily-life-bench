"""忽略了《时刻表.csv》的开行规律（如仅单日、仅工作日、隔日开行及过夜始发日奇偶）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_schedule_rule=True)
