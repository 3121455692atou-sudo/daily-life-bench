"""直接提取阿拉伯数字小写金额，忽略“大小写不一致时以中文大写为准”的规定"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_lowercase=True)
