"""把客户编号、纯数字身份证、手机、20位订单号当成 Excel 数值写入，丢前导零和精度"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, numbers_not_text=True)
