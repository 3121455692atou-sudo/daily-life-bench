"""production.json 改对了，但漏看密码重置邮件，.env.production 里填了已作废的旧密码。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_password_rotation=True)
