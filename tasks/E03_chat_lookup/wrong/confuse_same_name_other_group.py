"""跨群按人名搜 '11月房租转了'，把技术群同名同事当成合租室友，误以为全转齐了。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, confuse_same_name_other_group=True)
