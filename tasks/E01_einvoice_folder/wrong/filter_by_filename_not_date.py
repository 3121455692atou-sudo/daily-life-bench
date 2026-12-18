"""按文件名是否含 '11月' 筛票，而不是按 XML/OFD 里的开票日期。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, filter_by_filename=True)
