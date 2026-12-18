"""只替换了 word/document.xml 正文，漏掉页眉 header1.xml 和页脚 footer1.xml"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_header_footer=True)
