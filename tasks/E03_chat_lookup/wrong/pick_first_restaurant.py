"""拿了群里第一轮暂定的餐厅与时间，忽略后续改店和顺延拍板。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, pick_first_restaurant=True)
