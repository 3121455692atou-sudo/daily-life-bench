"""只搜 '老周'，漏看 10 月中旬改成 '周子航' 的系统消息，误判投影仪未还。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, miss_nickname_change=True)
