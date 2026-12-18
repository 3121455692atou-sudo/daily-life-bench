"""正则直接抓了林可发的新手机号，漏看下一行手滑打错一位的更正消息。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_typo_fix=True)
