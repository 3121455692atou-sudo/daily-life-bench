"""对不超过 4,000 元的劳务报酬在年度汇算时误用预扣阶段的减 800 而非乘 80%"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, labor_minus_800=True)
