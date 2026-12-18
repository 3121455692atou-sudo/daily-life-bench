"""忽略了沧宁市两次异地未备案普通就医的报销比例下调"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_out_of_town_penalty=True)
