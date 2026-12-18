"""只按最早一封 CTO 迁移邮件改了 5433 端口和初始连接池，漏了 DBA 后续更正。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, first_email_only=True)
