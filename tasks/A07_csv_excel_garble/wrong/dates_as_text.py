"""把下单日期存成纯文本字符串而不是 Excel 日期单元格"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, dates_as_text=True)
