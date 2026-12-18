"""修完所有 Python 代码（包括 db.py），但漏掉清理现存 data/erp.db 里的 SQLite Trigger。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_db_trigger_in_data=False)
