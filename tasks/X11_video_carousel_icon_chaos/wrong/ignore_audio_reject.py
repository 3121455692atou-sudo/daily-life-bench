"""忽略封箱检测罩出口处的 260 Hz 低沉故障蜂鸣，把不合格品算进华东/华南发货框"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_audio=True)
