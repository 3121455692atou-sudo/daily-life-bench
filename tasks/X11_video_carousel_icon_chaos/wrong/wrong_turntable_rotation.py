"""未连续追踪转盘顺/逆时针可变圈数（90/180/270/450度）旋转，误按进场顺序 FIFO 对应出罩纸箱"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, wrong_rotation=True)
