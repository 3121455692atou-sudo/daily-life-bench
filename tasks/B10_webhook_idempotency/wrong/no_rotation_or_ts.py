"""常见错误：漏做多 v1 密钥轮换支持和 ±300 秒时间戳容差校验"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="no_rotation_or_ts")
