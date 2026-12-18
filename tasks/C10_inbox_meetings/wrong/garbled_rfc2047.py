"""未解码 RFC 2047 邮件头，GB2312/GBK/UTF-8 编码的主题原样输出成 =?...?= 乱码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, garbled_rfc2047=True)
