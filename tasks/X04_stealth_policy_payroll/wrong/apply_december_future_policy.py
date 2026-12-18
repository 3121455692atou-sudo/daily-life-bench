"""只看最新签发日期不看生效月份，误把12月1日起施行的福利上调提前用到11月"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, apply_dec_future=True)
