"""不区分 PAD-01 与 PAD-02，顺着 '测试机' 关键词追到了拿走 2 号机的周子航。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, follow_wrong_device_chain=True)
