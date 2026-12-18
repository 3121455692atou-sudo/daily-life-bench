"""把记账表中标明“个人代购/自费”的消费错误地计入了旅行公账。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_personal_purchase=True)
