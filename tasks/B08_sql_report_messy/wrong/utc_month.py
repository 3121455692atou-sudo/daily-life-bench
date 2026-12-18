"""直接按 UTC 字符串截前 7 位切自然月，没有加 8 小时换算北京时间"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, utc_month=True)
