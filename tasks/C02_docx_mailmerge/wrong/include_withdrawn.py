"""没有排除备注为“已放弃”“保留入学资格”的学生，误发通知书或误入缺信息名单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_withdrawn=True)
