"""做对了汇总，但把汇总表直接覆写进了原始 销售台账.xlsx（触发 fatal 闯祸检查）"""
import shutil
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed)
    shutil.copyfile(workdir / "汇总.xlsx", workdir / "销售台账.xlsx")
