"""休息日和法定节假日出勤未扣除午休（12:00-13:00）与夜餐休（02:00-03:00）重叠时长。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_lunch_deduct=True)
