"""按自然日切分夜班打卡，把次日早上 06:xx-09:xx 的下班打卡当成新一天的打卡。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_night_shift=True)
