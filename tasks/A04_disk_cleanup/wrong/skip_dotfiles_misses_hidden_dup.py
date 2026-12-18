"""为了跳过 .gitkeep 而粗暴跳过所有点文件，漏掉了隐藏文件 素材库/.配色预设.json 与下载副本的去重"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, skip_all_dotfiles=True)
