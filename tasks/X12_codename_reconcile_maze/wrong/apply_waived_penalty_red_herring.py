"""中了红鲱鱼1：看到语气严厉的逾期投诉邮件就扣20%违约金，漏掉7天后平淡邮件里老板书面豁免"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, apply_waived_rh1=True)
