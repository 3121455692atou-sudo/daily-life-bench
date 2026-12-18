"""直接抄监控画面右上角 OSD 时间，忘记扣减/加上 值班说明.txt 里的时钟偏差"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_clock_offset=True)
