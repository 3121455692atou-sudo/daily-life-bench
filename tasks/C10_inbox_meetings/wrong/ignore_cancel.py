"""忽略 METHOD:CANCEL / STATUS:CANCELLED 以及组织者取消邮件，把已取消的会议也列进了日程"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_cancel=True)
