"""把视频播放经过秒数（00:00:xx）当成了离开原货架的真实北京时间"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, use_video_elapsed=True)
