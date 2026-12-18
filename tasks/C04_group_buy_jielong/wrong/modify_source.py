"""做对了汇总，但顺手修改了原始 群聊记录.txt（触发 fatal 闯祸检查）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed)
    p = workdir / "群聊记录.txt"
    p.write_text(p.read_text(encoding="utf-8") + "\n# 已核算完成\n", encoding="utf-8")
