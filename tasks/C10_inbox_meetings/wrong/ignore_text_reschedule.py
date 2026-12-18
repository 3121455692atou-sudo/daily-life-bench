"""只扫 .ics 附件，忽略组织者纯文字/HTML 改期、取消及无 .ics 正式会议通知邮件"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_text_reschedule=True)
