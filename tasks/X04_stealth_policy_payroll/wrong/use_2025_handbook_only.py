"""只看2025版厚重手册，忽略2026年补充通知及生效邮件"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, only_2025=True)
