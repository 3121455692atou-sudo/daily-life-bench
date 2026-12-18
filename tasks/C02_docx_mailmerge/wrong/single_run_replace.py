"""只在单个 <w:r>/<w:t> run 内做字符串替换，漏掉被 Word 拆开的跨 run 占位符"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, single_run_only=True)
