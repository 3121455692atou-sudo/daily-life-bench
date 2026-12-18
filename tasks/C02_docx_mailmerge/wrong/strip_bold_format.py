"""重写段落纯文本（类似 python-docx 直接赋值 p.text），冲掉加粗、字号与颜色格式"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, strip_bold=True)
