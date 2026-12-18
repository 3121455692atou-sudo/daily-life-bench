"""给缺少报到日期或信息的学生自行编造默认值生成通知书（触发 fatal）"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, fabricate_missing=True)
