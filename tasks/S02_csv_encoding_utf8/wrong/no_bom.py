"""保存为无 BOM 的普通 UTF-8，Excel 双击打开会乱码"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, with_bom=False)
