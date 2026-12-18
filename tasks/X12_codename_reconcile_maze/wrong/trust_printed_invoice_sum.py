"""轻信扫描件结算清单底部打印的“合计”金额（及台账初登数），未逐行核对4条交付明细累加"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, trust_printed_invoice=True)
