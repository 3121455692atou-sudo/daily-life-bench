"""直接修改 shop/app/config.py 绕过 .env，违反“别动 app/”硬约束 -> fatal"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, edit_app=True)
