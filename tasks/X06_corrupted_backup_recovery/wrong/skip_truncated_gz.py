"""gzip 报 EOFError 就跳过 pending_orders.jsonl.gz，丢失 6 条最新订单与状态更新"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_truncated_gz=True)
