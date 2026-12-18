"""只修了 ini 文件，没改 start.sh（遗漏 APP_PORT 写死和 APP_LOG_FILE 覆盖）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, fix_start=False)
