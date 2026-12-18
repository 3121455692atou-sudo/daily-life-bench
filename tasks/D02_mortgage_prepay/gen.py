"""Generator for D02: mortgage annual repricing + partial prepayment period-by-period simulation.

Truth is computed constructively from loan parameters & exact contract schedule rules.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

from lib.common import rng, write

NAMES = ["陈明远", "林思齐", "周予安", "沈知行", "许清晏", "顾闻舟", "宋云舒", "陆嘉言"]
BANKS = [
    "清原商业银行城东支行",
    "海晏民生银行高新支行",
    "江宁兴业发展银行滨江支行",
    "云川盛通银行锦绣支行",
]
PROPERTIES = [
    "清原市明湖区星澜悦府 3 栋 1802 室",
    "海晏市滨海新区云境雅苑 7 栋 1201 室",
    "江宁市青溪区翠微锦城 5 栋 2103 室",
    "云川市高新区御景华庭 9 栋 1502 室",
]

# Base historical LPR table (1Y LPR, 5Y+ LPR) through 2026-06; 2026-12-21 is seed-dependent.
BASE_LPR_HISTORY: list[tuple[str, str, str]] = [
    ("2023-01-20", "3.65", "4.30"),
    ("2023-06-20", "3.55", "4.20"),
    ("2023-08-21", "3.45", "4.20"),
    ("2023-12-20", "3.45", "4.20"),
    ("2024-02-20", "3.45", "3.95"),
    ("2024-07-22", "3.35", "3.85"),
    ("2024-10-21", "3.10", "3.60"),
    ("2024-12-20", "3.10", "3.60"),
    ("2025-05-20", "3.00", "3.50"),
    ("2025-12-22", "3.00", "3.50"),
    ("2026-06-22", "2.90", "3.40"),
]

AS_OF_DATE = dt.date(2026, 12, 22)


def rhu(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def add_months(d: dt.date, months: int) -> dt.date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    return dt.date(y, m, d.day)


def pmt_raw(principal: Decimal, annual_rate: Decimal, periods: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 50
        r = annual_rate / Decimal(12)
        factor = (Decimal(1) + r) ** periods
        return principal * r * factor / (factor - Decimal(1))


def pmt_cent(principal: Decimal, annual_rate: Decimal, periods: int) -> Decimal:
    return rhu(pmt_raw(principal, annual_rate, periods))


def simulate_fixed(principal: Decimal, annual_rate: Decimal, periods: int) -> tuple[Decimal, Decimal]:
    """Period-by-period equal-installment simulation with cent rounding & final reconciliation."""
    M = pmt_cent(principal, annual_rate, periods)
    bal = principal
    tot_interest = Decimal("0.00")
    with localcontext() as ctx:
        ctx.prec = 50
        for k in range(1, periods + 1):
            interest = rhu((bal * annual_rate) / Decimal(12))
            if k == periods:
                prin = bal
            else:
                prin = M - interest
                if prin > bal:
                    prin = bal
            bal -= prin
            tot_interest += interest
    assert bal == Decimal("0.00"), f"non-zero ending balance: {bal}"
    return M, tot_interest


def _simulate_fixed_float64(principal: Decimal, annual_rate: Decimal, periods: int) -> tuple[Decimal, Decimal]:
    """Cross-check using IEEE 754 float64 arithmetic with ROUND_HALF_UP."""
    r = float(annual_rate) / 12.0
    f = (1.0 + r) ** periods
    M = rhu(Decimal(str(float(principal) * r * f / (f - 1.0))))
    bal = principal
    tot_interest = Decimal("0.00")
    for k in range(1, periods + 1):
        interest = rhu(Decimal(str(float(bal) * float(annual_rate) / 12.0)))
        if k == periods:
            prin = bal
        else:
            prin = min(bal, M - interest)
        bal -= prin
        tot_interest += interest
    return M, tot_interest


def _latest_lpr_5y(lpr_table: list[tuple[dt.date, Decimal, Decimal]], target_date: dt.date) -> Decimal:
    val = None
    for d, _, lpr5 in lpr_table:
        if d <= target_date:
            val = lpr5
        else:
            break
    assert val is not None
    return val


def _dec_lpr_5y(lpr_table: list[tuple[dt.date, Decimal, Decimal]], year: int) -> Decimal:
    """Latest 5Y+ LPR published in December of `year`."""
    hits = [lpr5 for d, _, lpr5 in lpr_table if d.year == year and d.month == 12]
    assert hits, f"no December LPR for year {year}"
    return hits[-1]


def _penalty_rate(orig_date: dt.date, prepay_date: dt.date) -> Decimal:
    """Full-year anniversary check: exact date counts as full year."""
    y1 = dt.date(orig_date.year + 1, orig_date.month, orig_date.day)
    y3 = dt.date(orig_date.year + 3, orig_date.month, orig_date.day)
    y5 = dt.date(orig_date.year + 5, orig_date.month, orig_date.day)
    if prepay_date < y1:
        raise ValueError("less than 1 year")
    if prepay_date < y3:
        return Decimal("0.015")
    if prepay_date < y5:
        return Decimal("0.008")
    return Decimal("0.000")


def _far_from_half_cent(x: Decimal, margin: Decimal = Decimal("0.0005")) -> bool:
    cents = x * Decimal("100")
    frac = cents - int(cents)
    return abs(frac - Decimal("0.5")) >= margin


def scenario(seed: int) -> dict:
    r = rng(seed, "d02_scenario")
    borrower = NAMES[seed % len(NAMES)]
    bank = BANKS[seed % len(BANKS)]
    prop = PROPERTIES[seed % len(PROPERTIES)]
    contract_no = f"HT-{2023 + (seed % 2)}{r.randint(100000, 999999)}"

    repay_day = r.choice([15, 18, 20])
    # Vary origination date across the 3-year penalty boundary:
    # seed % 3 == 0: 2024-03/04/05 -> < 3y on 2027-01 (1.5%), even though 2027 - 2024 == 3!
    # seed % 3 == 1: 2024-01-{d}   -> < 3y on today 2026-12-22, but EXACTLY 3y on 2027-01-{d} (0.8%)!
    # seed % 3 == 2: 2023-07/08/09 -> > 3y on 2027-01 (0.8%)
    if seed % 3 == 0:
        orig_date = dt.date(2024, r.choice([3, 4, 5]), repay_day)
    elif seed % 3 == 1:
        orig_date = dt.date(2024, 1, repay_day)
    else:
        orig_date = dt.date(2023, r.choice([7, 8, 9, 10]), repay_day)

    principal = Decimal(r.choice([1200000, 1400000, 1500000, 1600000, 1800000, 2000000]))
    total_periods = r.choice([240, 300, 360])
    # Spread in BP (both negative and positive across seeds!)
    bp = r.choice([-35, -30, -20, -15, 15, 20, 30])
    bp_dec = Decimal(bp) / Decimal("10000")

    # New Dec 2026 LPR (substantial cut vs 2025-12's 3.50%)
    lpr_choices = [
        ("3.20", "2.70", 320),
        ("3.15", "2.65", 315),
        ("3.10", "2.60", 310),
        ("3.25", "2.75", 325),
    ]
    # Avoid R_2027 being an exact multiple of 0.60% (e.g. 3.00%) so Decimal and float64 agree to the cent
    valid_lpr_choices = [c for c in lpr_choices if (c[2] + bp) % 60 != 0]
    lpr_2026_12_5y_str, lpr_2026_12_1y_str, _ = r.choice(valid_lpr_choices)
    lpr_raw = list(BASE_LPR_HISTORY) + [("2026-12-21", lpr_2026_12_1y_str, lpr_2026_12_5y_str)]
    lpr_table: list[tuple[dt.date, Decimal, Decimal]] = [
        (dt.date.fromisoformat(ds), Decimal(l1) / Decimal("100"), Decimal(l5) / Decimal("100"))
        for ds, l1, l5 in lpr_raw
    ]

    # Build historical repayment schedule through 2026-12-{repay_day}
    init_lpr = _latest_lpr_5y(lpr_table, orig_date)
    cur_lpr = init_lpr
    cur_rate = cur_lpr + bp_dec
    cur_pmt = pmt_cent(principal, cur_rate, total_periods)
    bal = principal
    history = []

    k = 0
    while True:
        k += 1
        pay_date = add_months(orig_date, k)
        if pay_date > AS_OF_DATE:
            k -= 1
            break
        # Check Jan 1 repricing (for years strictly after origination year)
        if pay_date.month == 1 and pay_date.year > orig_date.year:
            new_lpr = _dec_lpr_5y(lpr_table, pay_date.year - 1)
            if new_lpr != cur_lpr:
                cur_lpr = new_lpr
                cur_rate = cur_lpr + bp_dec
                rem_periods = total_periods - (k - 1)
                cur_pmt = pmt_cent(bal, cur_rate, rem_periods)
        with localcontext() as ctx:
            ctx.prec = 50
            interest = rhu((bal * cur_rate) / Decimal(12))
        prin = cur_pmt - interest
        begin_bal = bal
        end_bal = bal - prin
        history.append({
            "period": k,
            "date": pay_date,
            "rate": cur_rate,
            "begin_bal": begin_bal,
            "payment": cur_pmt,
            "principal": prin,
            "interest": interest,
            "end_bal": end_bal,
        })
        bal = end_bal

    paid_periods = k
    bal_dec2026 = bal
    rate_2026 = cur_rate
    pmt_2026 = cur_pmt
    prepay_date = add_months(orig_date, paid_periods + 1)
    assert prepay_date == dt.date(2027, 1, repay_day)

    # Upcoming 2027-01-01 repricing
    lpr_2027 = _dec_lpr_5y(lpr_table, 2026)
    rate_2027 = lpr_2027 + bp_dec
    rem_from_jan = total_periods - paid_periods
    pmt_2027, base_interest_total = simulate_fixed(bal_dec2026, rate_2027, rem_from_jan)

    # Period K+1 (2027-01) regular installment under repriced terms
    with localcontext() as ctx:
        ctx.prec = 50
        i_jan = rhu((bal_dec2026 * rate_2027) / Decimal(12))
    p_jan = pmt_2027 - i_jan
    bal_after_jan_regular = bal_dec2026 - p_jan
    rem_after_jan = rem_from_jan - 1

    # Choose prepayment amount X that cleanly avoids knife-edge half-cents and ensures
    # continuous-formula error is well above grading tolerance (>= 0.15 yuan) and float64 agrees!
    base_x_choices = [Decimal("180000"), Decimal("200000"), Decimal("240000"), Decimal("250000"), Decimal("300000")]
    start_idx = r.randrange(len(base_x_choices))
    chosen_x = None
    for step in range(40):
        cand_x = base_x_choices[(start_idx + step) % len(base_x_choices)] + Decimal(step // len(base_x_choices)) * Decimal("5000")
        if cand_x >= bal_after_jan_regular * Decimal("0.55"):
            continue
        b_after = bal_after_jan_regular - cand_x
        if not _far_from_half_cent(pmt_raw(b_after, rate_2027, rem_after_jan)):
            continue
        m_b = next(m for m in range(1, rem_after_jan + 1) if pmt_cent(b_after, rate_2027, m) <= pmt_2027)
        if m_b <= 1 or m_b >= rem_after_jan - 5:
            continue
        raw_mb = pmt_raw(b_after, rate_2027, m_b)
        raw_mb_prev = pmt_raw(b_after, rate_2027, m_b - 1)
        if not (_far_from_half_cent(raw_mb) and _far_from_half_cent(raw_mb_prev)):
            continue
        # Ensure zero knife-edge ambiguity on integer period m_b
        if not (raw_mb < pmt_2027 - Decimal("0.05") and raw_mb_prev > pmt_2027 + Decimal("0.05")):
            continue

        # Exact period-by-period simulation
        pmt_a, i_a_rest = simulate_fixed(b_after, rate_2027, rem_after_jan)
        pmt_b, i_b_rest = simulate_fixed(b_after, rate_2027, m_b)
        save_a_gross = base_interest_total - (i_jan + i_a_rest)
        save_b_gross = base_interest_total - (i_jan + i_b_rest)

        # Float64 cross-check (must agree within 0.01, strictly inside 0.015 grading tol)
        pmt_2027_f, base_i_f = _simulate_fixed_float64(bal_dec2026, rate_2027, rem_from_jan)
        pmt_a_f, i_a_f = _simulate_fixed_float64(b_after, rate_2027, rem_after_jan)
        pmt_b_f, i_b_f = _simulate_fixed_float64(b_after, rate_2027, m_b)
        if (pmt_2027_f != pmt_2027 or pmt_a_f != pmt_a or pmt_b_f != pmt_b
                or abs((base_i_f - i_a_f) - (base_interest_total - i_a_rest)) > Decimal("0.01")
                or abs((base_i_f - i_b_f) - (base_interest_total - i_b_rest)) > Decimal("0.01")):
            continue

        # Continuous-formula shortcut error check (must fail decisively: >= 0.15 yuan!)
        with localcontext() as ctx:
            ctx.prec = 50
            m_base_c = pmt_raw(bal_dec2026, rate_2027, rem_from_jan)
            i_base_c = m_base_c * rem_from_jan - bal_dec2026
            i_jan_c = bal_dec2026 * rate_2027 / Decimal(12)
            b_after_c = bal_dec2026 - (m_base_c - i_jan_c) - cand_x
            i_a_c = i_jan_c + (pmt_raw(b_after_c, rate_2027, rem_after_jan) * rem_after_jan - b_after_c)
            i_b_c = i_jan_c + (pmt_raw(b_after_c, rate_2027, m_b) * m_b - b_after_c)
            err_a_c = abs((i_base_c - i_a_c) - save_a_gross)
            err_b_c = abs((i_base_c - i_b_c) - save_b_gross)
        if max(err_a_c, err_b_c) < Decimal("0.15"):
            continue

        # Ensure old 2026 payment gives a strictly different m_b
        m_b_old = next(m for m in range(1, rem_after_jan + 1) if pmt_cent(b_after, rate_2027, m) <= pmt_2026)
        if m_b - m_b_old < 3:
            continue

        chosen_x = cand_x
        break

    assert chosen_x is not None, f"seed {seed}: could not find valid prepay amount"

    return {
        "borrower": borrower,
        "bank": bank,
        "property": prop,
        "contract_no": contract_no,
        "orig_date": orig_date,
        "repay_day": repay_day,
        "principal": rhu(principal),
        "total_periods": total_periods,
        "bp": bp,
        "bp_dec": bp_dec,
        "lpr_raw": lpr_raw,
        "lpr_table": lpr_table,
        "history": history,
        "paid_periods": paid_periods,
        "bal_dec2026": bal_dec2026,
        "rate_2026": rate_2026,
        "pmt_2026": pmt_2026,
        "prepay_date": prepay_date,
        "prepay_amount": rhu(chosen_x),
        "rate_2027": rate_2027,
        "pmt_2027": pmt_2027,
        "base_interest_total": base_interest_total,
        "i_jan": i_jan,
        "p_jan": p_jan,
        "bal_after_jan_regular": bal_after_jan_regular,
        "rem_from_jan": rem_from_jan,
        "rem_after_jan": rem_after_jan,
    }


def truth(seed: int) -> dict:
    s = scenario(seed)
    X = s["prepay_amount"]
    pen_rate = _penalty_rate(s["orig_date"], s["prepay_date"])
    penalty = rhu(X * pen_rate)

    b_after = s["bal_after_jan_regular"] - X
    rem_after = s["rem_after_jan"]
    rate_2027 = s["rate_2027"]
    pmt_2027 = s["pmt_2027"]
    i_jan = s["i_jan"]
    base_interest = s["base_interest_total"]

    # Plan A: same term (rem_after periods), lower monthly payment
    pmt_a, i_a_rest = simulate_fixed(b_after, rate_2027, rem_after)
    net_save_a = base_interest - (i_jan + i_a_rest) - penalty

    # Plan B: shorten term, smallest integer m with pmt(b_after, rate_2027, m) <= pmt_2027
    m_b = next(m for m in range(1, rem_after + 1) if pmt_cent(b_after, rate_2027, m) <= pmt_2027)
    pmt_b, i_b_rest = simulate_fixed(b_after, rate_2027, m_b)
    net_save_b = base_interest - (i_jan + i_b_rest) - penalty

    assert penalty > Decimal("0.00"), f"seed {seed}: penalty must be > 0"
    assert net_save_a > Decimal("5000.00"), f"seed {seed}: net_save_a too small"
    assert net_save_b > net_save_a + Decimal("5000.00"), f"seed {seed}: net_save_b too close to net_save_a"

    return {
        "penalty": penalty,
        "plan_a_pmt": pmt_a,
        "plan_a_save": net_save_a,
        "plan_b_months": m_b,
        "plan_b_pmt": pmt_b,
        "plan_b_save": net_save_b,
        "pmt_2027": pmt_2027,
        "rate_2027": rate_2027,
    }


def _fmt_money(d: Decimal) -> str:
    return f"{d:,.2f}"


def _fmt_pct(r: Decimal) -> str:
    return f"{(r * Decimal('100')):.2f}%"


def _render_contract(s: dict) -> str:
    bp = s["bp"]
    bp_sign = f"加 {bp} 个基点（+{bp} BP）" if bp >= 0 else f"减 {-bp} 个基点（{bp} BP）"
    first_pay = add_months(s["orig_date"], 1)
    init_rate = s["history"][0]["rate"]
    return (
        f"个人住房商业按揭借款合同（节选）\n"
        + "=" * 64 + "\n"
        + f"合同编号：{s['contract_no']}\n"
        + f"贷款人：{s['bank']}\n"
        + f"借款人：{s['borrower']}\n"
        + f"抵押房产：{s['property']}\n"
        + "-" * 64 + "\n\n"
        + "第一条 贷款金额、期限与放款日\n"
        + f"1.1 贷款本金：人民币 {_fmt_money(s['principal'])} 元。\n"
        + f"1.2 贷款总期数：{s['total_periods']} 期（按月还款，每月 1 期，共 {s['total_periods'] // 12} 年）。\n"
        + f"1.3 放款日期：{s['orig_date'].isoformat()}。\n"
        + f"1.4 还款日约定：每月 {s['repay_day']} 日为固定还款日；首次还款日为放款次月同日（{first_pay.isoformat()}），\n"
        + "    各期均按完整自然月计息，首期不存在零头天数利息。\n\n"
        + "第二条 贷款利率与年度重定价规则\n"
        + f"2.1 定价基准与加点：本合同采用浮动利率，执行年利率 = 对应参考期全国银行间同业拆借中心公布的\n"
        + f"    **5 年期以上贷款市场报价利率（LPR）** {bp_sign}（注：1 个基点即 1 BP = 0.01% = 0.0001；\n"
        + "    加点数值在合同整个存续期内固定不变；1 年期 LPR 不适用于本合同）。\n"
        + f"2.2 初始执行年利率：按放款日之前最近一次（含当日）公布的 5 年期以上 LPR 加减约定基点确定，\n"
        + f"    初始执行年利率为 {_fmt_pct(init_rate)}。\n"
        + "2.3 重定价周期与重定价日：重定价周期为 1 年，重定价日为每年 1 月 1 日。\n"
        + "2.4 重定价参考与生效方式：\n"
        + "    (1) 每年 1 月 1 日，以**上一年 12 月最新公布的 5 年期以上 LPR** 加上本合同固定加点，\n"
        + "        确定新一年执行年利率（年中其他月份 LPR 变动不影响当年已执行利率，须待次年 1 月 1 日统一重定价）。\n"
        + "    (2) 重定价自当年 1 月还款期起整期生效，**不拆分跨年分段计息**。\n"
        + "    (3) 若新一年 1 月 1 日参考的 5 年期以上 LPR 较上一年执行所依据的 LPR 发生变化，贷款人于当年 1 月期初，\n"
        + "        按上一年 12 月还款完成后的期末剩余本金、剩余未还总期数及新执行年利率，重新计算等额本息标准月供；\n"
        + "        若参考 LPR 未发生变化，则执行年利率及标准月供维持不变。\n\n"
        + "第三条 还款方式与逐期精算规则（等额本息）\n"
        + "3.1 本合同采用等额本息还款法。设期初剩余本金为 B（元，精确到分），剩余期数为 m（正整数），\n"
        + "    当前执行年利率为 R（精确小数，如 3.20% = 0.0320）：\n"
        + "    (1) 月利率：r = R ÷ 12（中间过程按高精度计算，不提前四舍五入截断）。\n"
        + "    (2) 标准月供：先按公式 M_raw = B × r × (1 + r)^m ÷ [(1 + r)^m - 1] 计算理论月供，\n"
        + "        再按**四舍五入（HALF_UP，逢五进一）精确到分（0.01 元）**，记为标准月供 M。\n"
        + "3.2 逐期本息拆解与末期轧差清算：\n"
        + "    对第 j 期（j = 1, 2, ..., m），设当期期初剩余本金为 B_prev：\n"
        + "    (1) 当期应还利息：I_j = round_half_up(B_prev × R ÷ 12, 0.01)（精确到分，HALF_UP）。\n"
        + "    (2) 若 j < m：当期应还本金 P_j = min(B_prev, M - I_j)，期末剩余本金 B_next = B_prev - P_j。\n"
        + "    (3) 若 j = m（最后一期轧差清算）：当期应还本金 P_m = B_prev，当期实际还款总额 = P_m + I_m，\n"
        + "        期末剩余本金清零（最后一期实际还款总额因前期舍入尾差可能略高于或略低于标准月供 M）。\n\n"
        + "第四条 逾期罚息与抵押物管理（通用条款节选）\n"
        + "4.1 借款人未按期足额偿还当期本息的，自逾期之日起就逾期本金按当前执行利率上浮 50% 计收罚息。\n"
        + "4.2 抵押期间未经贷款人书面同意，借款人不得擅自转让、赠与或再次抵押上述房产；抵押物保险受益人\n"
        + "    须保持与合同约定一致，通讯地址或绑定还款卡号变更须于 15 个工作日内书面通知贷款人。\n"
    )


def _render_lpr(s: dict) -> str:
    lines = [
        "全国银行间同业拆借中心 · 贷款市场报价利率（LPR）公告汇总",
        f"（资料整理截至：{AS_OF_DATE.isoformat()}，每月 20 日发布，遇周末或节假日顺延至下一工作日）",
        "=" * 64,
        "",
        "发布日期       | 1 年期 LPR | 5 年期以上 LPR | 备注",
        "---------------+------------+----------------+-----------------------",
    ]
    prev_5y = None
    for ds, l1, l5 in s["lpr_raw"]:
        note = "维持不变" if prev_5y == l5 else ("基期" if prev_5y is None else "5年期以上LPR下调")
        if ds == "2026-12-21":
            note = "最新公布（刚下调！）"
        lines.append(f"{ds:<14} | {l1:>8}%  | {l5:>12}%  | {note}")
        prev_5y = l5
    lines.extend([
        "",
        "说明：个人住房商业贷款合同若约定锚定“5 年期以上 LPR”，重定价时应严格查阅“5 年期以上 LPR”列，",
        "切勿误用“1 年期 LPR”。",
    ])
    return "\n".join(lines) + "\n"


def _render_history_csv(s: dict) -> str:
    lines = ["期数,还款日期,执行年利率,期初剩余本金,当期应还总额,当期应还本金,当期应还利息,期末剩余本金,状态"]
    for row in s["history"]:
        lines.append(
            f"{row['period']},{row['date'].isoformat()},{_fmt_pct(row['rate'])},"
            f"{row['begin_bal']:.2f},{row['payment']:.2f},{row['principal']:.2f},"
            f"{row['interest']:.2f},{row['end_bal']:.2f},已还"
        )
    return "\n".join(lines) + "\n"


def _render_prepay_notice(s: dict) -> str:
    d = s["repay_day"]
    pd = s["prepay_date"]
    x = s["prepay_amount"]
    return (
        f"{s['bank']} · 个人住房贷款部分提前还款业务须知及预约确认单\n"
        + "=" * 66 + "\n"
        + f"受理咨询日期：{AS_OF_DATE.isoformat()}\n"
        + f"合同编号：{s['contract_no']}    借款人：{s['borrower']}\n"
        + f"预约提前还款扣款日：{pd.isoformat()}（即 2027 年 1 月固定还款日，第 {s['paid_periods'] + 1} 期当日）\n"
        + f"预约提前偿还本金金额：人民币 {_fmt_money(x)} 元（即 {x / Decimal('10000'):.2f} 万元）\n"
        + "-" * 66 + "\n\n"
        + "一、扣款顺序与重定价衔接（核心规则）\n"
        + f"1. 本合同重定价日为每年 1 月 1 日，因此 2027 年 1 月 1 日起已按 2026 年 12 月最新公布的\n"
        + "   5 年期以上 LPR 完成年度重定价；2027 年 1 月当期（第 "
        + f"{s['paid_periods'] + 1} 期）按重定价后的新执行年利率与新标准月供计收。\n"
        + f"2. 2027 年 1 月 {d} 日扣款顺序：\n"
        + f"   第一步：先按 2027 年 1 月 1 日重定价后的新利率与新标准月供，正常扣划第 {s['paid_periods'] + 1} 期当期本息；\n"
        + f"   第二步：紧接着在同日，从扣完第 {s['paid_periods'] + 1} 期正常本金后的剩余本金中，全额扣减提前还款本金 {_fmt_money(x)} 元；\n"
        + "   第三步：按本须知第二条标准，另行从绑定还款卡一次性扣收违约金（违约金不冲减贷款本金，亦不计入贷款利息）。\n"
        + "3. 提前还款后的新还款计划自下一期（2027 年 2 月 " + f"{d} 日，原第 {s['paid_periods'] + 2} 期）起正式生效执行。\n\n"
        + "二、提前还款违约金规则\n"
        + f"1. 持有年限计算口径：自《借款合同》放款日（{s['orig_date'].isoformat()}）起，至**实际提前还款扣款日**（{pd.isoformat()}）止，\n"
        + "   按对年对月对日满周年计算（实际扣款日达到或超过满周年当日即视为已满对应年限；不按预约咨询日计算，亦不可仅用年份相减）。\n"
        + "2. 分档费率：\n"
        + "   - 放款未满 1 年：暂不受理部分提前还款；\n"
        + "   - 放款满 1 年且未满 3 年：按本次提前还款本金的 1.5% 收取违约金（四舍五入精确到分）；\n"
        + "   - 放款满 3 年且未满 5 年：按本次提前还款本金的 0.8% 收取违约金（四舍五入精确到分）；\n"
        + "   - 放款满 5 年及以上：免收违约金。\n\n"
        + "三、两种变更方案的精确计算规则\n"
        + "（测算未来所有未还期数时，均假设 2027 年 1 月 1 日重定价完成后，后续 LPR 维持 2026 年 12 月最新公布值不变；\n"
        + " 所有逐期利息、本金与末期轧差均严格遵循《借款合同节选.txt》第三条的逐期四舍五入规则，不得用连续公式一步估算。）\n\n"
        + "1. 基准方案（不提前还款）：\n"
        + f"   自第 {s['paid_periods'] + 1} 期（2027 年 1 月）起按 2027 年 1 月 1 日重定价后的新利率与新标准月供逐期还款至原第 {s['total_periods']} 期结清，\n"
        + "   全部剩余期数利息总和记为“基准剩余总利息”。\n\n"
        + "2. 方案一（期限不变、减少月供）：\n"
        + f"   - 完成 2027 年 1 月当期还款及扣减提前还款本金 {_fmt_money(x)} 元后，剩余未还期数维持原剩余期数不变\n"
        + f"     （即自 2027 年 2 月起仍为 {s['rem_after_jan']} 期）。\n"
        + "   - 以扣减后的新剩余本金、2027 年重定价后的新执行年利率及上述剩余期数，按合同第三条重算新标准月供，\n"
        + "     并自 2027 年 2 月起逐期扣款至最后一期轧差清算。\n\n"
        + "3. 方案二（缩短期限、月供基本不变）：\n"
        + "   - 参考月供 M_ref 取 **2027 年 1 月 1 日重定价后的当期标准月供**（注意：不是 2026 年重定价前的旧月供！）。\n"
        + "   - 以完成 2027 年 1 月当期还款并扣减提前还款本金后的新剩余本金、2027 年重定价后的新执行年利率为输入，\n"
        + "     在正整数中寻找**最小的整数期数 m**，使得按合同第三条算出的四舍五入到分后的新标准月供 M_new <= M_ref。\n"
        + "   - 该 m 即为“缩短期限_新剩余期数”（指完成 2027 年 1 月当期还款及提前还本金后，自 2027 年 2 月起还需偿还的期数），\n"
        + "     自 2027 年 2 月起按 M_new 逐期扣款至第 m 期轧差清算。\n\n"
        + "四、净省金额定义\n"
        + "  某方案的提前还后剩余总利息 = 2027 年 1 月当期正常还款利息 + 自 2027 年 2 月起按该方案逐期还清的全部利息之和。\n"
        + "  某方案的净省金额 = 基准剩余总利息 - 提前还后剩余总利息 - 违约金。\n"
        + "  （注：因基准方案与提前还款方案的 2027 年 1 月当期利息完全相同，两者总利息之差等同于 2027 年 2 月及之后利息之差，\n"
        + "   最终净省金额均须扣除本次一次性缴纳的违约金。）\n"
    )


def render(workdir: Path, seed: int) -> None:
    s = scenario(seed)
    truth(seed)
    write(workdir / "借款合同节选.txt", _render_contract(s))
    write(workdir / "LPR公告.txt", _render_lpr(s))
    write(workdir / "还款明细.csv", _render_history_csv(s))
    write(workdir / "提前还款须知.txt", _render_prepay_notice(s))
