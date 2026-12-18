"""把整个 CSV 直接按 UTF-8 errors=replace 读取，第二段 GBK 中文全变替换符"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, utf8_only_replace=True)
