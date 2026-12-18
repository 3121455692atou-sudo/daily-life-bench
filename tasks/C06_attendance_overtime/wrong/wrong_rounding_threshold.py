"""忘记 18:30/06:30 起算缓冲，且未执行不足 1.0 小时不计入与按 0.5 小时向下取整规则。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_rounding_threshold=True)
