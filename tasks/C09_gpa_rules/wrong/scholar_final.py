"""奖学金只看最终成绩，补考/重修补回来的不及格没算"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, scholar_final=True)
