"""用 len(items) < page_size 判断翻页结束，遇到短页/空页时提前终止漏单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, stop_on_short_page=True)
