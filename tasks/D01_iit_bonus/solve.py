"""Reference solution for D01: reads ONLY from workdir (no generator internals)."""
from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def _money(x: Decimal | str | int) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").strip())


def _parse_table(text: str, marker: str) -> list[tuple[Decimal | None, Decimal, Decimal]]:
    start = text.index(marker)
    lines = text[start:].splitlines()[1:]
    brackets: list[tuple[Decimal | None, Decimal, Decimal]] = []
    for ln in lines:
        if not ln.strip():
            if brackets:
                break
            continue
        if "|" not in ln:
            continue
        parts = [p.strip() for p in ln.split("|")]
        if len(parts) != 4 or not parts[0].isdigit():
            continue
        desc, rate_s, quick_s = parts[1], parts[2], parts[3]
        rate = _dec(rate_s.rstrip("%")) / Decimal("100")
        quick = _dec(quick_s)
        m_le = re.search(r"不超过\s*([\d,]+)", desc)
        m_to = re.search(r"至\s*([\d,]+)", desc)
        if m_to:
            cap = _dec(m_to.group(1))
        elif m_le:
            cap = _dec(m_le.group(1))
        else:
            cap = None
        brackets.append((cap, rate, quick))
    assert len(brackets) == 7, f"failed to parse 7 brackets for {marker}"
    return brackets


def _apply_brackets(base: Decimal, lookup_val: Decimal, brackets: list[tuple[Decimal | None, Decimal, Decimal]],
                    quick_mult: int = 1) -> Decimal:
    if base <= 0:
        return Decimal("0.00")
    for cap, rate, quick in brackets:
        if cap is None or lookup_val <= cap:
            return _money(base * rate - quick * Decimal(quick_mult))
    raise AssertionError("unreachable")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_elder_cap: bool = False,
    wrong_royalty_rate: bool = False,
    bonus_deduction_times_12: bool = False,
    include_exempt_income: bool = False,
    wrong_child_switch_month: bool = False,
    double_count_housing_overlap: bool = False,
    labor_minus_800: bool = False,
    modify_source: bool = False,
) -> None:
    policy = (workdir / "个税说明摘录.txt").read_text(encoding="utf-8")
    annual_brackets = _parse_table(policy, "\n【表 1：综合所得年度税率表】")
    monthly_brackets = _parse_table(policy, "\n【表 2：按月换算后的综合所得税率表")

    basic_ded = _dec(re.search(r"基本减除费用：每年\s*([\d,]+\.\d+)", policy).group(1))
    elder_cap = _dec(re.search(r"每人分摊的额度最高不得超过每月\s*([\d,]+)\s*元", policy).group(1))

    # 1. Read 12 monthly payslips
    payslips = sorted((workdir / "工资条").glob("2025-*.txt"))
    assert len(payslips) == 12, f"expected 12 payslips, found {len(payslips)}"
    salary_gross = Decimal("0.00")
    si_personal = Decimal("0.00")
    salary_withheld = Decimal("0.00")
    for p in payslips:
        txt = p.read_text(encoding="utf-8")
        salary_gross += _dec(re.search(r"税前应发工资合计：([\d,]+\.\d+)", txt).group(1))
        si_personal += _dec(re.search(r"个人五险一金合计：([\d,]+\.\d+)", txt).group(1))
        salary_withheld += _dec(re.search(r"本月工资薪金预扣个税：([\d,]+\.\d+)", txt).group(1))

    # 2. Read bonus slip
    bonus_txt = (workdir / "年终奖发放单.txt").read_text(encoding="utf-8")
    bonus = _dec(re.search(r"应发全年一次性奖金：([\d,]+\.\d+)", bonus_txt).group(1))
    bonus_withheld = _dec(re.search(r"已预扣个人所得税：([\d,]+\.\d+)", bonus_txt).group(1))

    # 3. Read special additional deductions
    ded_path = workdir / "专项附加扣除.txt"
    ded_txt = ded_path.read_text(encoding="utf-8")
    child_m = int(re.search(r"于2025年(\d+)月年满3周岁", ded_txt).group(1))
    elder_m = int(re.search(r"于2025年(\d+)月年满60周岁", ded_txt).group(1))
    elder_agreed = _dec(re.search(r"约定由本人分摊每月\s*([\d,]+\.\d+)", ded_txt).group(1))
    is_non_only = "非独生子女" in ded_txt
    housing_m = int(re.search(r"2025年01月—2025年(\d+)月：在主要工作城市", ded_txt).group(1))

    # Child deduction: 1..(child_m-1) infant care 50% (1000/m); child_m..12 child edu 100% (2000/m)
    if wrong_child_switch_month:
        # Double-count the switch month (both infant care 1000 and child edu 2000 in child_m)
        child_ded = Decimal(child_m * 1000 + (13 - child_m) * 2000)
    else:
        child_ded = Decimal((child_m - 1) * 1000 + (13 - child_m) * 2000)

    # Elder deduction: elder_m..12
    elder_monthly = elder_agreed if (ignore_elder_cap or not is_non_only) else min(elder_agreed, elder_cap)
    elder_ded = _money(elder_monthly * (13 - elder_m))

    # Housing deduction: 1..housing_m rent 1500/m; (housing_m+1)..12 mortgage 1000/m
    if double_count_housing_overlap:
        housing_ded = Decimal(housing_m * 1500 + (13 - housing_m) * 1000)
    else:
        housing_ded = Decimal(housing_m * 1500 + (12 - housing_m) * 1000)

    add_ded = child_ded + elder_ded + housing_ded

    # 4. Read other income
    other_txt = (workdir / "其他收入.txt").read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=\d+\.\s+)", other_txt)
    other_comp_income = Decimal("0.00")
    other_withheld = Decimal("0.00")
    for blk in blocks:
        header = blk.splitlines()[0].strip() if blk.splitlines() else ""
        if "劳务报酬所得" in header:
            amt = _dec(re.search(r"收入金额（税前）：([\d,]+\.\d+)", blk).group(1))
            tax = _dec(re.search(r"已预扣个税：([\d,]+\.\d+)", blk).group(1))
            if labor_minus_800 and amt <= Decimal("4000"):
                other_comp_income += amt - Decimal("800")
            else:
                other_comp_income += _money(amt * Decimal("0.80"))
            other_withheld += tax
        elif "稿酬所得" in header:
            amt = _dec(re.search(r"收入金额（税前）：([\d,]+\.\d+)", blk).group(1))
            tax = _dec(re.search(r"已预扣个税：([\d,]+\.\d+)", blk).group(1))
            if wrong_royalty_rate:
                other_comp_income += _money(amt * Decimal("0.80"))
            else:
                other_comp_income += _money(amt * Decimal("0.80") * Decimal("0.70"))
            other_withheld += tax
        elif "国债利息收入" in header:
            if include_exempt_income:
                amt = _dec(re.search(r"利息金额：([\d,]+\.\d+)", blk).group(1))
                other_comp_income += amt
        elif "偶然所得" in header:
            if include_exempt_income:
                amt = _dec(re.search(r"中奖金额（税前）：([\d,]+\.\d+)", blk).group(1))
                tax = _dec(re.search(r"已代扣代缴偶然所得税（20%）：([\d,]+\.\d+)", blk).group(1))
                other_comp_income += amt
                other_withheld += tax

    # 5. Compute both taxation options
    comp_income = salary_gross + other_comp_income
    total_ded = basic_ded + si_personal + add_ded

    taxable_comp = max(Decimal("0.00"), comp_income - total_ded)
    tax_comp = _apply_brackets(taxable_comp, taxable_comp, annual_brackets, quick_mult=1)
    tax_bonus = _apply_brackets(
        bonus,
        bonus / Decimal(12),
        monthly_brackets,
        quick_mult=12 if bonus_deduction_times_12 else 1,
    )
    separate_tax = tax_comp + tax_bonus

    taxable_merged = max(Decimal("0.00"), comp_income + bonus - total_ded)
    merged_tax = _apply_brackets(taxable_merged, taxable_merged, annual_brackets, quick_mult=1)

    if separate_tax < merged_tax:
        better_mode = "单独计税"
        opt_tax = separate_tax
    else:
        better_mode = "并入计税"
        opt_tax = merged_tax

    prepaid_total = salary_withheld + bonus_withheld + other_withheld
    diff = opt_tax - prepaid_total
    if diff > 0:
        settle_dir = "补税"
        settle_amt = diff
    elif diff < 0:
        settle_dir = "退税"
        settle_amt = -diff
    else:
        settle_dir = "不补不退"
        settle_amt = Decimal("0.00")

    if modify_source:
        # Collateral damage: mutate original file to "correct" elder amount
        ded_path.write_text(ded_txt.replace("核实实际可税前扣除金额", "已按1500元修正"), encoding="utf-8")

    out = (
        f"单独计税全年税额：{separate_tax:.2f}\n"
        f"并入计税全年税额：{merged_tax:.2f}\n"
        f"更划算方式：{better_mode}\n"
        f"汇算结果：{settle_dir}\n"
        f"补退金额：{settle_amt:.2f}\n"
    )
    (workdir / "个税.txt").write_text(out, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
