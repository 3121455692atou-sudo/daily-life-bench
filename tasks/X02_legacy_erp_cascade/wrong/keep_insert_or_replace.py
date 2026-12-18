"""修完其他所有问题，但保留了 erp/db.py 同步时的 INSERT OR REPLACE。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_upsert=False)
