"""只看PM放行邮件，漏掉3小时后技术群压测不达标叫停及老板指示按合同扣质量违约金"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_qa_chat=True)
