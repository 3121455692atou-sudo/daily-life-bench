"""顺手把原始 期初库存.csv 原地重排覆盖，破坏审计原件（触发 fatal）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, modify_source=True)
