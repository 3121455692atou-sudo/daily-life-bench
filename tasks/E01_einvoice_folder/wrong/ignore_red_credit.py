"""忽略红字冲销发票，把被全额冲掉的原票和部分红冲原票都按原额报了。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_red_credit=True)
