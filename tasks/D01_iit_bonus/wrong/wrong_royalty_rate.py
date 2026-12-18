"""稿酬所得忘了再减按 70%，只减除了 20% 费用"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_royalty_rate=True)
