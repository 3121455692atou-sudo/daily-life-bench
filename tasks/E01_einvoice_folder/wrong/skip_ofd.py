"""只解析 .xml，跳过所有 .ofd 发票（漏掉纯 OFD 发票和 OFD 红字冲销）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, skip_ofd=True)
