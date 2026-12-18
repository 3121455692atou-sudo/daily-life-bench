"""修了 default.ini、production.ini 和 start.sh，但漏看 config/local.d/ 里的历史 hotfix"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, fix_local_d=False)
