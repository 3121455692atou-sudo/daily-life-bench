"""准确读出了周三柱状图数值，但忽略图底小灰字注释里的内部测试单扣减。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, ignore_footnote=True)
