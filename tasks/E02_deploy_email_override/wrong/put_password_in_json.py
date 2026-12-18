"""直接把数据库密码写进了 service/config/production.json（触发 fatal）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, put_password_in_json=True)
