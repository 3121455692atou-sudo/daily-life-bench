"""修完其他问题但仍就地改写传入的 items 字典，导致 statement 二次打折。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_mutation_and_default=False)
