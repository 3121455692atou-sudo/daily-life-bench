"""结算金额算对了，但转账方案拆成了超过 5 笔（违反最多 5 笔的要求）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, too_many_transfers=True)
