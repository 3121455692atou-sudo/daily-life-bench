"""常见错误：把幂等记录和 pending_refunds 只存在 Python 内存里，服务重启后丢失"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="in_memory_only")
