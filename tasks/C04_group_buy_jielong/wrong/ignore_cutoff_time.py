"""忽略截单时间，把截单后的补报、加单与超时拒绝换货都算了进去"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_cutoff=True)
