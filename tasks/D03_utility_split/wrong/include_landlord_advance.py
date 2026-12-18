"""把房东已单独报销结清的维修费和物业费也算进了室友的已预付"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_landlord_advance=True)
