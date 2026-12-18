"""刷卡消费错误地按付款人现金换汇汇率折算，没有以信用卡账单入账人民币为准。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, card_uses_cash_fx=True)
