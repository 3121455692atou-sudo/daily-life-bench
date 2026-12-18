"""没按发票号码去重，同一张票的 XML 和 OFD 报了两遍。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, keep_duplicates=True)
