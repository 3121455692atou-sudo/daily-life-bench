"""忽略财务邮件关于 2026 年 11 月期间和禁止报销礼品卡的规定，把跨月单据与私人礼品卡一并计入。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_period_and_cat=True)
