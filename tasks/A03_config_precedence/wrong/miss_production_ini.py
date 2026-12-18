"""从 start.sh 删掉了写死的 APP_PORT，但忘了 config/production.ini 里还是老端口"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, fix_prod_ini=False)
