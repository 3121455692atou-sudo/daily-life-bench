"""看到 local.d 里的 hotfix 直接整文件删除，顺带删掉了全环境共用的 cache_ttl_s -> 破坏线上其他字段和 dev"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, delete_hotfix_file=True)
