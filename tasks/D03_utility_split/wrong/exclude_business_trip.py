"""轻信群聊里室友的抱怨，把其出差 17 天从在住天数里扣掉了"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, exclude_business_trip=True)
