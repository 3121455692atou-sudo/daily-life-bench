"""剥离 HTML 标签但未解码 HTML 实体（&amp; / &#26102; 等），导致地点保留 &amp; 且数字实体字段解析失败"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, raw_html_entities=True)
