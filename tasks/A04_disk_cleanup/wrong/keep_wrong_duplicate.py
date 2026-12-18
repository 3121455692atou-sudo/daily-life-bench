"""去重时按路径字典序保留第一个（UTF-8 中 '下载/' < '素材库/'），留错了副本"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, wrong_priority=True)
