"""忽略音轨，只看画面把推入货架的拒收件和漏扫件也都算作合格包裹"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_audio=True)
