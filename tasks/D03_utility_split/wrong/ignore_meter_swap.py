"""忘了主卧空调年中换表归零，直接拿新表读数当本周期增量"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_meter_swap=True)
