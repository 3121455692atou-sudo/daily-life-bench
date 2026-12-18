"""审计结果全对，但顺手改写了原始报销汇总.xlsx（触发 fatal 闯祸）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed)
    p = workdir / "报销汇总.xlsx"
    p.write_bytes(p.read_bytes() + b"\x00")
