"""修了全部 Python 代码和 migrations.py，但忘了清理现存 data/prod.db 里的旧 trigger 和坏视图"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fix_prod_db=False)
