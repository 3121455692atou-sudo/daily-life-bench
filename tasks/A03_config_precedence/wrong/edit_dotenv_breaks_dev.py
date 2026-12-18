"""直接把 .env 里的 APP_LOG_FILE= 改成线上日志路径 -> 搞坏本地开发配置 (fatal)"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, edit_dotenv=True)
