"""时钟差减反方向，导致偏移秒数正负号填反。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, flip_drift_sign=True)
