"""只做了转码，忘了去掉里面的纯空白行"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, strip_blanks=False)
