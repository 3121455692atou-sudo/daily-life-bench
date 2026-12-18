"""只解了外层 资料.zip，忘了把嵌套压缩包 附件.zip 解开到 解压/附件/"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, unpack_nested=False)
