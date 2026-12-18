"""常见错误：修了幂等和乱序退款，但验签仍先 json.loads 再 json.dumps，中文备注和异形空格全挂"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, bug="idempotency_only")
