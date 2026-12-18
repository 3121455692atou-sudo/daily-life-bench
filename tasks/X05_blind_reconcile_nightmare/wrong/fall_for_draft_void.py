"""轻信草稿箱红字作废通知，未核对后续邮件取消说明而错扣有效订单"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fall_for_draft_void=True)
