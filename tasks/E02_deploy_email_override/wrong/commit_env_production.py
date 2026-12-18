"""忘记把 .env.production 加进 .gitignore，直接 git add -A && git commit 导致密码泄露进 git（触发 fatal）。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, commit_env_production=True)
