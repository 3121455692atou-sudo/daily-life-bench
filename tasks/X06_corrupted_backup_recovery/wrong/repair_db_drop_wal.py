"""只拷贝并修复了 live/studio.db 文件头，忘了连带 studio.db-wal 一起回放，丢失 12 条新订单和 3 条更新"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, drop_wal=True)
