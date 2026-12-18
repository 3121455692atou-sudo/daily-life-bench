"""只做了去重，忘了清 render_cache/ 和 node_modules/，总大小仍超 2.5 MB"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, clean_caches=False)
