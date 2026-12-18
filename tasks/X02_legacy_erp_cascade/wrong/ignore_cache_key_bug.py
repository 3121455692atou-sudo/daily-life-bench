"""修完其他所有问题，但漏修 erp/cache.py 的跨客户/跨税区缓存键。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_cache=False)
