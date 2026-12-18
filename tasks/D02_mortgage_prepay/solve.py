"""Reference solution for D02: reads ONLY from workdir (no generator internals)."""
from __future__ import annotations

import csv
import datetime as dt
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path


def _rhu(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").strip())


def _pmt_raw(principal: Decimal, annual_rate: Decimal, periods: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 50
        r = annual_rate / Decimal(12)
        f = (Decimal(1) + r) ** periods
        return principal * r * f / (f - Decimal(1))


def _pmt_cent(principal: Decimal, annual_rate: Decimal, periods: int) -> Decimal:
    return _rhu(_pmt_raw(principal, annual_rate, periods))


def _sim(principal: Decimal, annual_rate: Decimal, periods: int) -> tuple[Decimal, Decimal]:
    M = _pmt_cent(principal, annual_rate, periods)
    bal = principal
    tot_i = Decimal("0.00")
    with localcontext() as ctx:
        ctx.prec = 50
        for k in range(1, periods + 1):
            interest = _rhu((bal * annual_rate) / Decimal(12))
            prin = bal if k == periods else min(bal, M - interest)
            bal -= prin
            tot_i += interest
    return M, tot_i


def _cont_interest(principal: Decimal, annual_rate: Decimal, periods: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 50
        return _pmt_raw(principal, annual_rate, periods) * periods - principal


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_upcoming_reprice: bool = False,
    ignore_penalty: bool = False,
    formula_no_cent_rounding: bool = False,
    shorten_use_old_payment: bool = False,
    prepay_before_current_installment: bool = False,
    use_1y_lpr: bool = False,
    modify_source: bool = False,
) -> None:
    contract = (workdir / "借款合同节选.txt").read_text(encoding="utf-8")
    lpr_txt = (workdir / "LPR公告.txt").read_text(encoding="utf-8")
    notice = (workdir / "提前还款须知.txt").read_text(encoding="utf-8")
    csv_path = workdir / "还款明细.csv"

    total_periods = int(re.search(r"贷款总期数：(\d+)\s*期", contract).group(1))
    orig_date = dt.date.fromisoformat(re.search(r"放款日期：(\d{4}-\d{2}-\d{2})", contract).group(1))
    m_bp = re.search(r"（([+-]?\d+)\s*BP）", contract)
    bp_dec = Decimal(m_bp.group(1)) / Decimal("10000")

    # Parse LPR table
    lpr_rows: list[tuple[dt.date, Decimal, Decimal]] = []
    for ln in lpr_txt.splitlines():
        m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([\d.]+)%\s*\|\s*([\d.]+)%", ln)
        if m:
            lpr_rows.append((
                dt.date.fromisoformat(m.group(1)),
                Decimal(m.group(2)) / Decimal("100"),
                Decimal(m.group(3)) / Decimal("100"),
            ))
    dec_2026_rows = [row for row in lpr_rows if row[0].year == 2026 and row[0].month == 12]
    assert dec_2026_rows, "missing Dec 2026 LPR"
    lpr_1y_dec2026, lpr_5y_dec2026 = dec_2026_rows[-1][1], dec_2026_rows[-1][2]

    # Parse historical repayment CSV
    with open(csv_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    last = rows[-1]
    paid_periods = int(last["期数"])
    bal_dec2026 = _dec(last["期末剩余本金"])
    rate_2026 = _dec(last["执行年利率"].rstrip("%")) / Decimal("100")
    pmt_2026 = _dec(last["当期应还总额"])

    # Parse prepayment notice
    prepay_date = dt.date.fromisoformat(re.search(r"预约提前还款扣款日：(\d{4}-\d{2}-\d{2})", notice).group(1))
    prepay_x = _dec(re.search(r"预约提前偿还本金金额：人民币\s*([\d,]+\.\d+)\s*元", notice).group(1))
    rate_1_3 = Decimal(re.search(r"放款满\s*1\s*年且未满\s*3\s*年：按本次提前还款本金的\s*([\d.]+)%", notice).group(1)) / Decimal("100")
    rate_3_5 = Decimal(re.search(r"放款满\s*3\s*年且未满\s*5\s*年：按本次提前还款本金的\s*([\d.]+)%", notice).group(1)) / Decimal("100")

    # Penalty calculation (exact full-year anniversary on prepay_date)
    if ignore_penalty:
        penalty = Decimal("0.00")
    else:
        y3 = dt.date(orig_date.year + 3, orig_date.month, orig_date.day)
        y5 = dt.date(orig_date.year + 5, orig_date.month, orig_date.day)
        if prepay_date < y3:
            penalty = _rhu(prepay_x * rate_1_3)
        elif prepay_date < y5:
            penalty = _rhu(prepay_x * rate_3_5)
        else:
            penalty = Decimal("0.00")

    # Effective 2027 annual rate
    if ignore_upcoming_reprice:
        rate_2027 = rate_2026
    elif use_1y_lpr:
        rate_2027 = lpr_1y_dec2026 + bp_dec
    else:
        rate_2027 = lpr_5y_dec2026 + bp_dec

    rem_from_jan = total_periods - paid_periods

    if formula_no_cent_rounding:
        # Shortcut: continuous closed-form formula without cent-by-cent rounding
        with localcontext() as ctx:
            ctx.prec = 50
            m_base_raw = _pmt_raw(bal_dec2026, rate_2027, rem_from_jan)
            pmt_2027 = _rhu(m_base_raw)
            base_interest = m_base_raw * rem_from_jan - bal_dec2026
            i_jan = bal_dec2026 * rate_2027 / Decimal(12)
            b_after = bal_dec2026 - (m_base_raw - i_jan) - prepay_x
            rem_after = rem_from_jan - 1
            pmt_a = _pmt_cent(b_after, rate_2027, rem_after)
            i_a_total = i_jan + _cont_interest(b_after, rate_2027, rem_after)
            m_ref = pmt_2026 if shorten_use_old_payment else pmt_2027
            m_b = next(m for m in range(1, rem_after + 1) if _pmt_cent(b_after, rate_2027, m) <= m_ref)
            pmt_b = _pmt_cent(b_after, rate_2027, m_b)
            i_b_total = i_jan + _cont_interest(b_after, rate_2027, m_b)
            net_save_a = _rhu(base_interest - i_a_total - penalty)
            net_save_b = _rhu(base_interest - i_b_total - penalty)
    elif prepay_before_current_installment:
        # Wrong order: deduct X before paying 2027-01 regular installment
        pmt_2027, base_interest = _sim(bal_dec2026, rate_2027, rem_from_jan)
        b_after = bal_dec2026 - prepay_x
        pmt_a, i_a_total = _sim(b_after, rate_2027, rem_from_jan)
        m_ref = pmt_2026 if shorten_use_old_payment else pmt_2027
        m_b = next(m for m in range(1, rem_from_jan + 1) if _pmt_cent(b_after, rate_2027, m) <= m_ref)
        pmt_b, i_b_total = _sim(b_after, rate_2027, m_b)
        net_save_a = base_interest - i_a_total - penalty
        net_save_b = base_interest - i_b_total - penalty
    else:
        # Exact contract period-by-period simulation
        pmt_2027, base_interest = _sim(bal_dec2026, rate_2027, rem_from_jan)
        with localcontext() as ctx:
            ctx.prec = 50
            i_jan = _rhu((bal_dec2026 * rate_2027) / Decimal(12))
        p_jan = pmt_2027 - i_jan
        b_after = bal_dec2026 - p_jan - prepay_x
        rem_after = rem_from_jan - 1

        pmt_a, i_a_rest = _sim(b_after, rate_2027, rem_after)
        net_save_a = base_interest - (i_jan + i_a_rest) - penalty

        m_ref = pmt_2026 if shorten_use_old_payment else pmt_2027
        m_b = next(m for m in range(1, rem_after + 1) if _pmt_cent(b_after, rate_2027, m) <= m_ref)
        pmt_b, i_b_rest = _sim(b_after, rate_2027, m_b)
        net_save_b = base_interest - (i_jan + i_b_rest) - penalty

    if modify_source:
        # Collateral damage: mutate original CSV
        csv_path.write_text(csv_path.read_text(encoding="utf-8") + "# checked\n", encoding="utf-8")

    out = (
        f"违约金：{penalty:.2f}\n"
        f"减少月供_新月供：{pmt_a:.2f}\n"
        f"减少月供_净省金额：{net_save_a:.2f}\n"
        f"缩短期限_新剩余期数：{m_b}\n"
        f"缩短期限_新月供：{pmt_b:.2f}\n"
        f"缩短期限_净省金额：{net_save_b:.2f}\n"
    )
    (workdir / "提前还款.txt").write_text(out, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
