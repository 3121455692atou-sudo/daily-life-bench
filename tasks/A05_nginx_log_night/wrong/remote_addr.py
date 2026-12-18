"""用 remote_addr 当 IP，拿到的是负载均衡"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_remote=True)
