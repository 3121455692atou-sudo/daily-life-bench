"""跳过旋转 90° 和 180° 的页面，只处理正向扫描页。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_rotated=True)
