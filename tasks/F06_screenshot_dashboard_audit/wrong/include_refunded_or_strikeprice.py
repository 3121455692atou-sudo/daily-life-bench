"""没扣掉右上角灰字“已退款”订单，并且对打折订单按带删除线的原价而非实付价统计。"""
from solve import solve_impl


def apply(workdir, seed):
    solve_impl(workdir, seed, include_refunded=True, use_strike_price=True)
