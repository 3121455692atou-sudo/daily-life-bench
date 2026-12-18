"""只匹配纯 11 位数字，漏掉了 138-1234-5678 带横杠格式的手机号"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_hyphen=True)
