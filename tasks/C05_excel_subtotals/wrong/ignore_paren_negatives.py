"""把会计括号负数 (1,200.00) / （２，１００．５０） 错按正数累加"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_paren_negatives=True)
