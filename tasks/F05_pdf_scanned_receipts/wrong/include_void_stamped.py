"""只读黑字数字、忽略票面大红“已作废 / VOID”印章，把作废单据算进报销总额。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_void=True)
