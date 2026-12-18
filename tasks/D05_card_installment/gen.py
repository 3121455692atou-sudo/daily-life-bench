"""Generator for D05: credit-card statement, revolving interest and installment IRR.

Truth is computed from the generated transactions (each one knows its posting date and cycle),
never by parsing the rendered files.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from lib.common import rng, write

D = dt.date
EXPORT_END = D(2026, 12, 13)
DAILY = Decimal("0.0005")

CN_SHOPS = ["美团外卖", "盒马鲜生", "滴滴出行", "京东商城", "中石化加油站", "瑞幸咖啡", "永辉超市", "猫眼电影",
            "乐动健身", "优衣库(万象城店)", "山姆会员店", "叮咚买菜", "网易严选", "海底捞火锅", "屈臣氏", "高德打车",
            "星巴克", "华润万家", "顺丰速运", "当当网"]
JP_SHOPS = ["LAWSON SHINJUKU", "UNIQLO GINZA", "BIC CAMERA YURAKUCHO", "ICHIRAN SHIBUYA", "DON QUIJOTE NAMBA",
            "MATSUMOTOKIYOSHI OSAKA", "SUKIYABASHI DINING", "JR WEST TICKET OFFICE", "TOKYU HANDS", "FAMILYMART KYOTO"]
BIG_SHOPS = ["数码官方商城", "宜家家居", "苏宁易购", "携程旅行-机票", "家电旗舰店"]


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def params(seed: int) -> dict:
    r = rng(seed, "params")
    d = r.choice([5, 6, 7, 8, 9, 10])
    return {
        "d": d,
        "limit": r.choice([15000, 18000, 20000, 25000]),
        "temp": r.choice([5000, 8000, 10000]),
        "fee": {3: r.choice(["0.75", "0.80"]), 6: r.choice(["0.68", "0.70", "0.72"]),
                12: r.choice(["0.55", "0.60", "0.65", "0.70"]), 24: r.choice(["0.62", "0.64"])},
        "card": f"{r.randint(1000, 9999)}",
        "jpy_rate": Decimal(str(r.choice([0.0471, 0.0473, 0.0476, 0.0479, 0.0482]))),
    }


def stmt_dates(p: dict) -> dict:
    d = p["d"]
    a = D(2026, 10, d)
    b = D(2026, 11, d)
    c = D(2026, 12, d)
    nxt = D(2027, 1, d)
    return {"A": a, "B": b, "C": c, "N": nxt, "due_B": b + dt.timedelta(days=20),
            "due_C": c + dt.timedelta(days=20), "due_N": nxt + dt.timedelta(days=20)}


def post_date(tx: dict) -> D | None:
    """Posting rules of the card agreement (第十三条)."""
    if tx["status"] != "成功" or tx["type"] == "预授权":
        return None
    if tx["type"] == "还款":
        return tx["tday"]
    if tx["foreign"] or tx["type"] == "费用":
        return tx["tday"] + dt.timedelta(days=3)
    return tx["tday"] + dt.timedelta(days=1)


def transactions(seed: int) -> list[dict]:
    p = params(seed)
    sd = stmt_dates(p)
    r = rng(seed, "tx")
    d = p["d"]
    txs: list[dict] = []
    day = dt.timedelta(days=1)

    def add(tday, typ, desc, cny, foreign=None, status="成功", tag=""):
        tx = {"tday": tday, "type": typ, "desc": desc, "cny": money(cny) if cny is not None else None,
              "foreign": foreign, "status": status, "tag": tag}
        txs.append(tx)
        return tx

    def cn_amount(lo=18, hi=680):
        return money(r.uniform(lo, hi))

    def jp(tday, tag=""):
        yen = r.choice([r.randint(3, 60) * 100 + r.choice([0, 80, 50]), r.randint(800, 26000)])
        cny = money(Decimal(yen) * p["jpy_rate"] * Decimal(str(r.uniform(0.997, 1.004))))
        shop = r.choice(JP_SHOPS)
        add(tday, "消费", shop, cny, foreign=("JPY", yen), tag=tag)
        add(tday, "费用", f"货币转换费({shop})", money(cny * Decimal("0.015")), tag=tag)

    def rand_day(lo: D, hi: D) -> D:
        return lo + dt.timedelta(days=r.randint(0, (hi - lo).days))

    # ---- cycle B (posted in (Oct d, Nov d]) — exported range starts Oct d+1 (trade date)
    b_lo, b_hi = D(2026, 10, d + 1), D(2026, 11, d - 2)
    for _ in range(r.randint(9, 12)):
        add(rand_day(b_lo, b_hi), "消费", r.choice(CN_SHOPS), cn_amount())
    jp_b = rand_day(D(2026, 10, d + 3), D(2026, 11, d - 4))
    jp(jp_b)
    add(D(2026, 11, d - 1), "消费", r.choice(CN_SHOPS), cn_amount(60, 900), tag="E2")
    y_a = money(r.uniform(2600, 7800))
    add(D(2026, 10, d + 17), "还款", "还款-手机银行转账", -y_a)

    # ---- cycle C (posted in (Nov d, Dec d])
    add(D(2026, 11, d), "消费", r.choice(CN_SHOPS), cn_amount(150, 900), tag="E1")
    jp(D(2026, 11, d - 2), tag="E6")
    trip0 = D(2026, 11, d + 5)
    for i in range(r.randint(3, 5)):
        jp(trip0 + dt.timedelta(days=r.randint(0, 5)))
    c_lo, c_hi = D(2026, 11, d + 1), D(2026, 12, d - 2)
    for _ in range(r.randint(8, 11)):
        add(rand_day(c_lo, c_hi), "消费", r.choice(CN_SHOPS), cn_amount())
    # partial refund of an online order
    ref_day = D(2026, 11, d + 2)
    order = add(ref_day, "消费", r.choice(["京东商城", "网易严选", "当当网"]), cn_amount(400, 1200), tag="refunded")
    add(ref_day + dt.timedelta(days=r.randint(6, 9)), "退货", "退货-" + order["desc"],
        -money(order["cny"] * Decimal(str(r.choice([0.3, 0.4, 0.5])))), tag="refund")
    # hotel pre-authorisation, then completion with the real amount
    pa_day = D(2026, 11, d + 13)
    hold = money(r.choice([1500, 2000, 2500, 3000]))
    add(pa_day, "预授权", "酒店预授权-锦程酒店", hold, tag="preauth")
    add(pa_day + dt.timedelta(days=2), "预授权完成", "锦程酒店", money(r.uniform(680, float(hold) - 200)), tag="preauth_done")
    # a declined swipe
    add(rand_day(c_lo, c_hi), "消费", r.choice(CN_SHOPS), cn_amount(200, 900), status="失败", tag="failed")
    # boundary: traded the day before the statement date -> posts on the statement date -> this cycle
    add(D(2026, 12, d - 1), "消费", r.choice(CN_SHOPS), cn_amount(40, 500), tag="E3")

    # ---- after the statement date (next cycle)
    add(D(2026, 12, d), "消费", r.choice(CN_SHOPS), cn_amount(80, 700), tag="E4")
    jp(D(2026, 12, d - 2), tag="E5")
    for _ in range(r.randint(1, 3)):
        add(rand_day(D(2026, 12, d + 1), EXPORT_END), "消费", r.choice(CN_SHOPS), cn_amount())

    # ---- big purchases inside cycle C so the statement exceeds the fixed limit (temp limit expired)
    def cyc(tx):
        pd = post_date(tx)
        if pd is None or tx["type"] == "还款":
            return None
        if sd["A"] < pd <= sd["B"]:
            return "B"
        if sd["B"] < pd <= sd["C"]:
            return "C"
        if pd > sd["C"]:
            return "N"
        return None

    s_now = sum((t["cny"] for t in txs if cyc(t) == "C"), Decimal(0))
    target = money(p["limit"] + r.uniform(700, p["temp"] - 600))
    rest = target - s_now
    assert rest > 1500, (rest, s_now, target)
    k = int(rest // Decimal(7800)) + 1
    cuts = sorted(money(rest * Decimal(str(r.uniform(0.25, 0.75)))) for _ in range(k - 1)) if k > 1 else []
    parts, prev = [], Decimal(0)
    for c in cuts + [rest]:
        parts.append(c - prev)
        prev = c
    shops = r.sample(BIG_SHOPS, len(parts))
    for amt, shop in zip(parts, shops):
        add(rand_day(D(2026, 11, d + 3), D(2026, 11, 28)), "消费", shop, amt, tag="big")

    # ---- repayment of statement B, in two parts
    x_b = sum((t["cny"] for t in txs if cyc(t) == "B"), Decimal(0))
    r1 = money(r.choice([1000, 1500, 2000, 3000]))
    add(D(2026, 11, d + 8), "还款", "还款-手机银行转账", -r1)
    add(D(2026, 11, d + 19), "还款", "还款-手机银行转账", -(x_b - r1))

    for t in txs:
        t["post"] = post_date(t)
        t["cycle"] = cyc(t) if t["type"] != "还款" else ("B" if sd["A"] < t["tday"] <= sd["B"] else "C")
    txs.sort(key=lambda t: (t["tday"], t["type"] != "预授权", t["desc"]))
    return txs


def irr_annual(n: int, fee_pct: str, principal: Decimal = Decimal("10000"), due: bool = True) -> float:
    """Annualised IRR (monthly IRR x 12, in %) of an installment plan.

    Each period: principal/n (floored to cents, remainder in period 1) + principal*fee.
    due=True: first installment is paid on this statement's due date (time 0).
    """
    per = (principal / n).quantize(Decimal("0.01"), rounding="ROUND_DOWN")
    first = principal - per * (n - 1)
    fee = money(principal * Decimal(fee_pct) / 100)
    pays = [float(first + fee)] + [float(per + fee)] * (n - 1)
    shift = 0 if due else 1

    def npv(m):
        return float(principal) - sum(pv / (1 + m) ** (k + shift) for k, pv in enumerate(pays))

    lo, hi = 0.0, 0.2
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(mid) > 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2 * 12 * 100


def truth(seed: int) -> dict:
    p = params(seed)
    sd = stmt_dates(p)
    txs = transactions(seed)
    c = [t for t in txs if t["cycle"] == "C" and t["type"] != "还款"]
    s = sum((t["cny"] for t in c), Decimal(0))
    fees = sum((t["cny"] for t in c if t["type"] == "费用"), Decimal(0))
    over = max(Decimal(0), s - p["limit"])
    m = money(Decimal("0.1") * (s - over - fees) + over + fees)
    base = sum((t["cny"] * (sd["due_C"] - t["post"]).days for t in c if t["type"] != "费用"), Decimal(0))
    base += (s - m) * (sd["due_N"] - sd["due_C"]).days
    interest = money(base * DAILY)
    return {"S": s, "M": m, "I": interest, "apr": round(irr_annual(12, p["fee"][12]), 4)}


# ---------------------------------------------------------------- render

def _fmt_amt(x: Decimal | None) -> str:
    return "" if x is None else f"{x:.2f}"


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    sd = stmt_dates(p)
    txs = transactions(seed)
    d = p["d"]

    head = [f"瀚海银行信用卡交易明细（卡号尾号 {p['card']}）",
            f"查询区间：2026-10-{d + 1:02d} 至 2026-12-13（按交易日）",
            "导出时间：2026-12-14 09:12:40", ""]
    rows = ["交易日,交易类型,交易摘要,交易币种,交易金额,入账币种,入账金额,状态"]
    for t in txs:
        if t["foreign"]:
            cur, famt = t["foreign"][0], f"{t['foreign'][1]:.2f}"
        else:
            cur, famt = "CNY", _fmt_amt(t["cny"])
        posted = "" if t["type"] == "预授权" or t["status"] != "成功" else _fmt_amt(t["cny"])
        rows.append(",".join([f"{t['tday']:%Y/%m/%d}", t["type"], t["desc"], cur, famt, "CNY", posted, t["status"]]))
    rows += ["", "注：入账金额以银行最终清算为准；本明细不作为对账单。"]
    write(workdir / "交易明细.csv", "\r\n".join(head + rows) + "\r\n", encoding="gbk")

    write(workdir / "账户信息.txt", ACCOUNT.format(
        card=p["card"], d=d, limit=f"{p['limit']:,}", temp=f"{p['temp']:,}", tot=f"{p['limit'] + p['temp']:,}"))

    # previous statement summary (B)
    b = [t for t in txs if t["cycle"] == "B" and t["type"] != "还款"]
    x_b = sum((t["cny"] for t in b), Decimal(0))
    y_a = -sum((t["cny"] for t in txs if t["type"] == "还款" and t["cycle"] == "B"), Decimal(0))
    m_b = money(x_b * Decimal("0.1") + sum((t["cny"] for t in b if t["type"] == "费用"), Decimal(0)) * Decimal("0.9"))
    write(workdir / "上期账单.txt", LAST_STMT.format(
        card=p["card"], b=sd["B"], due=sd["due_B"], y_a=f"{y_a:,.2f}", x_b=f"{x_b:,.2f}", m_b=f"{m_b:,.2f}",
        start=sd["A"] + dt.timedelta(days=1)))

    write(workdir / "信用卡章程节选.txt", RULES.format(d=d, dd=d + 20))

    f = p["fee"]
    write(workdir / "分期页面截图文字.txt", APP.format(
        f3=f[3], f6=f[6], f12=f[12], f24=f[24],
        a3=f"{irr_annual(3, f[3]):.2f}", a6=f"{irr_annual(6, f[6]):.2f}",
        fee12=f"{money(Decimal(10000) * Decimal(f[12]) / 100):.2f}"))


ACCOUNT = """瀚海银行 白金信用卡 账户信息（App“我的卡片”页面抄下来的）

卡号：6258 **** **** {card}
账单日：每月 {d} 日
固定信用额度：{limit} 元
临时额度：+{temp} 元（有效期 2026-11-01 至 2026-11-30，到期自动失效）
  ——11 月去日本前申请的，当时总额度显示 {tot} 元
年费：已免
自动还款：未开通（每月自己手动还）
"""

LAST_STMT = """【瀚海银行信用卡】11 月账单（卡号尾号 {card}）

账单日：{b:%Y-%m-%d}
到期还款日：{due:%Y-%m-%d}
账单周期：记账日 {start:%Y-%m-%d} 至 {b:%Y-%m-%d}

上期应还金额：{y_a}
本期还款：-{y_a}
本期新增（消费、费用，已扣退货）：{x_b}
本期应还金额：{x_b}
本期最低还款额：{m_b}

还款状态：已于到期还款日前全额还清
"""

RULES = """瀚海银行信用卡章程（节选）

第十二条 账单日与到期还款日
一、账单日以账户信息为准。每期账单包含上一账单日次日起至本账单日（含账单日当天）记账的全部交易。
二、到期还款日为账单日后第 20 天。例：账单日为 12 月 {d} 日的，到期还款日为 12 月 {dd} 日。

第十三条 记账日
一、境内人民币交易（含预授权完成交易），记账日为交易日的次日。
二、境外交易和外币交易，记账日为交易日后第 3 天（例：3 日交易，6 日记账）。该笔交易产生的货币转换费与该笔交易同日记账。
三、退货的记账日为退货交易日的次日。
四、还款以资金到账日为记账日。交易明细中“还款”的交易日即到账日。
五、预授权只占用额度，不记账，以预授权完成交易为准；状态为“失败”的交易不记账。

第十四条 入账金额
外币交易按银行清算后的人民币金额入账，以交易明细中的“入账金额”为准，不按交易当日牌价折算。

第十五条 本期应还金额
本期应还金额 = 上期应还金额 − 本期还款 + 本期新增记账交易（消费、费用、利息，扣除退货）。

第十六条 最低还款额
一、本期最低还款额 = 额度内消费款 × 10% + 超限部分 × 100% + 费用和利息 × 100% + 上期最低还款额未还部分 × 100% + 本期应还分期金额 × 100%，结果四舍五入到分。
二、超限部分 = 本期应还金额中超过信用额度的部分（不足 0 的按 0 计）；额度内消费款 = 本期应还金额 − 超限部分 − 费用和利息。
三、计算超限部分时，信用额度以账单日当天有效的额度为准。临时额度到期后不再计入。
四、本期应还金额低于 100 元的，最低还款额为本期应还金额。

第十七条 免息还款期与循环利息
一、在到期还款日（含当日）前全额还清本期应还金额的，本期账单内的消费享受免息待遇，不计利息。每期账单单独判断。
二、未在到期还款日前全额还清的，本期账单内的全部消费款（不论已还多少）均不享受免息待遇，自每一笔消费的记账日起，至该笔款项还清之日止，按日利率万分之五计收循环利息。具体为：
  （一）计息天数含起息当天，不含还清当天；
  （二）退货款项自其记账日起冲减对应消费的计息本金；
  （三）货币转换费等费用和利息本身不计息（不计复利）；
  （四）还款按“先费用和利息、后消费本金”的顺序冲抵，冲抵消费本金的部分自还款记账日起停止计息。
三、利息按天累计，合计后四舍五入到分。
四、按时还了最低还款额的，不收取违约金。
"""

APP = """（瀚海银行 App「账单分期」页面，截图转文字，2026-12-14）

本期账单可分期金额  ****  （点击眼睛查看）

请选择分期期数
┌──────────────────────────────────────────┐
│ 3 期    每期手续费率 {f3}%    参考年化利率 {a3}%        │
│ 6 期    每期手续费率 {f6}%    参考年化利率 {a6}%        │
│ 12 期   每期手续费率 {f12}%   【限时优惠】              │
│ 24 期   每期手续费率 {f24}%                            │
└──────────────────────────────────────────┘

费用说明
· 手续费分期收取：每期手续费 = 分期本金 × 每期手续费率，四舍五入到分。
· 每期应还本金 = 分期本金 ÷ 期数（保留到分，舍去），除不尽的尾差计入第 1 期。
· 办理成功后，第 1 期本金和第 1 期手续费计入本期账单，在本期到期还款日还款；以后各期随每月账单还款。
· 参考年化利率按内部收益率（IRR）法计算，年化利率 = 月 IRR × 12。
· 示例：分期 10,000.00 元、12 期，每期本金 833.33 元（第 1 期 833.37 元），每期手续费 {fee12} 元。

[ 下一步 ]
"""
