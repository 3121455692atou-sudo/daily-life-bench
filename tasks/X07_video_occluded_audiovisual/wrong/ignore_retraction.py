"""只记录每个包裹首次停入货架的位置，忽略视频后段被二次撤走转移或退件的包裹"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_retraction=True)
