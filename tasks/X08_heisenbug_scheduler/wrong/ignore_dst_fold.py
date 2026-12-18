"""修了并发、数据库、精度、幂等和汇总，但漏修 DST 夏令时春跳顺延与秋回 fold=0 规则"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_dst=False)
