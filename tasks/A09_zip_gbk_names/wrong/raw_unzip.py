"""直接 ZipFile.extractall() 解压，文件名全成 cp437 乱码且没转码没解内层包"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, raw_unzip=True)
