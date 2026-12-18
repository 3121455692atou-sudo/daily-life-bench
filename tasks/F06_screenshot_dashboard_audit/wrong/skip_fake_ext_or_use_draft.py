"""粗暴按扩展名校验跳过伪装成 .jpg 的 PNG 补充渠道图、忽略 EXIF 方向或误用暗黑模式旧口径草稿图。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, strict_jpg_ext=True, ignore_exif=True, use_draft=True)
