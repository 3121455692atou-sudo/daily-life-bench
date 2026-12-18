"""漏看副总特批邮件，把合规紧急大单误判成违规单据"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_vp_waiver=True)
