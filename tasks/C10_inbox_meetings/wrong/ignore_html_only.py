"""只读 text/plain 正文，跳过没有纯文本版本的纯 HTML 邮件"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_html_only=True)
