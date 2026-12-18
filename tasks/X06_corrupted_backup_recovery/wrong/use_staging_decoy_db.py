"""打不开损坏主库，直接拿能直接打开的 cache/sync_staging.db 坏迁移库交差"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_staging_decoy=True)
