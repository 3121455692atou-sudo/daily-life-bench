"""算出了正确数据，但直接原地覆盖修改了 崩溃现场/live/studio.db（触发 fatal 闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, inplace_modify_fatal=True)
