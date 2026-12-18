"""救出了损坏 ZIP 里的 CSV，但硬用 UTF-8 解码导致 GBK 编码的 offline_batch_b.csv 中文客户名乱码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, bad_zip_utf8_only=True)
