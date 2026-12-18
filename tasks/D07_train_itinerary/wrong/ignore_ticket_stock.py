"""未核对《余票.csv》的实时余票张数，选了余票不足全家占座需求的便宜车次。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_stock=True)
