"""把最后一版 #接龙之前已经被吸收的聊天改单又重复套了一遍"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, double_apply_edits=True)
