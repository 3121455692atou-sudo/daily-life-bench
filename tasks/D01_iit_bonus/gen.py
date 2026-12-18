"""Generator for D01: 2025 Individual Income Tax annual settlement & year-end bonus taxation.

Truth is computed constructively from generated records, never by re-parsing rendered files.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, write

ANNUAL_BRACKETS: list[tuple[Decimal | None, Decimal, Decimal]] = [
    (Decimal("36000"), Decimal("0.03"), Decimal("0")),
    (Decimal("144000"), Decimal("0.10"), Decimal("2520")),
    (Decimal("300000"), Decimal("0.20"), Decimal("16920")),
    (Decimal("420000"), Decimal("0.25"), Decimal("31920")),
    (Decimal("660000"), Decimal("0.30"), Decimal("52920")),
    (Decimal("960000"), Decimal("0.35"), Decimal("85920")),
    (None, Decimal("0.45"), Decimal("181920")),
]

MONTHLY_BONUS_BRACKETS: list[tuple[Decimal | None, Decimal, Decimal]] = [
    (Decimal("3000"), Decimal("0.03"), Decimal("0")),
    (Decimal("12000"), Decimal("0.10"), Decimal("210")),
    (Decimal("25000"), Decimal("0.20"), Decimal("1410")),
    (Decimal("35000"), Decimal("0.25"), Decimal("2660")),
    (Decimal("55000"), Decimal("0.30"), Decimal("4410")),
    (Decimal("80000"), Decimal("0.35"), Decimal("7160")),
    (None, Decimal("0.45"), Decimal("15160")),
]

NAMES = ["林致远", "周明轩", "沈清歌", "许嘉禾", "顾言川", "宋知遥", "陈景行", "陆明薇"]
COMPANIES = [
    "清原星河数科有限公司",
    "海晏云帆软件科技有限公司",
    "江宁晨光信息技术有限公司",
    "云川智联网络科技有限公司",
]
CITIES = ["清原市", "海晏市", "江宁市", "云川市"]
DEPTS = ["数据平台部", "研发中心", "架构与基础平台部", "产品技术部"]
SIBLING_ROLES = ["弟弟", "妹妹", "哥哥", "姐姐"]


def money(x: Decimal | int | str) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calc_annual_tax(taxable: Decimal) -> Decimal:
    if taxable <= 0:
        return Decimal("0.00")
    for cap, rate, quick in ANNUAL_BRACKETS:
        if cap is None or taxable <= cap:
            return money(taxable * rate - quick)
    raise AssertionError("unreachable")


def calc_bonus_tax(bonus: Decimal) -> Decimal:
    if bonus <= 0:
        return Decimal("0.00")
    avg = bonus / Decimal(12)
    for cap, rate, quick in MONTHLY_BONUS_BRACKETS:
        if cap is None or avg <= cap:
            return money(bonus * rate - quick)
    raise AssertionError("unreachable")


def _si_breakdown(base: Decimal) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
    """Personal & employer monthly social insurance + housing fund breakdown."""
    personal = {
        "养老保险": money(base * Decimal("0.08")),
        "医疗保险": money(base * Decimal("0.02")),
        "失业保险": money(base * Decimal("0.005")),
        "住房公积金": money(base * Decimal("0.12")),
    }
    employer = {
        "养老保险": money(base * Decimal("0.16")),
        "医疗保险": money(base * Decimal("0.08")),
        "失业保险": money(base * Decimal("0.005")),
        "工伤保险": money(base * Decimal("0.004")),
        "住房公积金": money(base * Decimal("0.12")),
    }
    return personal, employer


def scenario(seed: int) -> dict:
    r = rng(seed, "d01_scenario")
    want_merged = (seed % 2 == 1)
    want_owe = (not want_merged) and ((seed // 2) % 2 == 1)

    emp_name = NAMES[seed % len(NAMES)]
    company = COMPANIES[seed % len(COMPANIES)]
    city = CITIES[seed % len(CITIES)]
    dept = DEPTS[seed % len(DEPTS)]
    emp_id = f"EMP{2021 + (seed % 4)}{1000 + r.randint(100, 899)}"
    sibling_role = SIBLING_ROLES[seed % len(SIBLING_ROLES)]

    child_turn3_month = r.randint(4, 8)
    child_turn3_day = r.randint(6, 24)
    elder_turn60_month = r.randint(3, 8)
    elder_turn60_day = r.randint(5, 25)
    elder_agreed = Decimal(r.choice([1700, 1800, 1900, 2000, 2100]))
    housing_switch_month = r.randint(5, 9)

    if want_merged:
        # Moderate income: calibrate base_h1 so T_comp sits cleanly in [14k, 25k] (3% bracket),
        # while bonus sits in 10% separate bracket (~40k-48k), so merging saves ~550-1300 yuan.
        add_ded_est = (
            Decimal((child_turn3_month - 1) * 1000 + (13 - child_turn3_month) * 2000)
            + Decimal((13 - elder_turn60_month) * 1500)
            + Decimal(housing_switch_month * 1500 + (12 - housing_switch_month) * 1000)
        )
        allowance = Decimal(r.choice([700, 800]))
        perf_choices = [700, 800, 900, 1000]
        si_base_h1 = Decimal(r.choice([8200, 8500, 8800]))
        si_base_h2 = si_base_h1 + Decimal(r.choice([600, 800]))
        bonus = Decimal(r.choice([40000, 42000, 45000, 48000]))
        labor_small = Decimal(r.choice([2400, 2800, 3000, 3200]))
        labor_large = Decimal(r.choice([5500, 6000, 6500]))
        royalty = Decimal(r.choice([6000, 7000, 8000]))
        si_est = (si_base_h1 + si_base_h2) * Decimal("6") * Decimal("0.225")
        other_est = (labor_small + labor_large) * Decimal("0.80") + royalty * Decimal("0.56")
        raise_h2 = Decimal(r.choice([800, 1000]))
        target_tcomp = Decimal(r.choice([17000, 19000, 21000, 23000]))
        needed_salary = target_tcomp + Decimal("60000") + si_est + add_ded_est - other_est
        # 12 * base_h1 + 6 * raise_h2 + 12 * allowance + 12 * avg_perf ~= needed_salary
        raw_b1 = (needed_salary - Decimal("6") * raise_h2 - Decimal("12") * allowance - Decimal("10200")) / Decimal("12")
        base_h1 = (raw_b1 / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("100")
        base_h2 = base_h1 + raise_h2
    elif want_owe:
        # High income: T_comp sits cleanly in 25% bracket (~320k-380k),
        # bonus in 10% separate bracket (~90k-130k) -> separate is much cheaper,
        # and underwithholding on labor/royalty (20% < 25%) + unupdated payroll rent gives 补税.
        base_h1 = Decimal(r.choice([32000, 33000, 34000]))
        base_h2 = base_h1 + Decimal(r.choice([2500, 3000, 3500]))
        allowance = Decimal(r.choice([1500, 2000]))
        perf_choices = [2500, 3000, 3500, 4000, 4500]
        si_base_h1 = Decimal(r.choice([22000, 23000, 24000]))
        si_base_h2 = si_base_h1 + Decimal(r.choice([1500, 2000]))
        bonus = Decimal(r.choice([96000, 108000, 120000, 132000]))
        labor_small = Decimal(r.choice([2800, 3000, 3200, 3500]))
        labor_large = Decimal(r.choice([14000, 16000, 18000]))
        royalty = Decimal(r.choice([10000, 12000, 14000]))
    else:
        # Mid-high income: T_comp sits cleanly in 20% bracket (~165k-230k),
        # bonus in 10% separate bracket (~72k-108k) -> separate is much cheaper,
        # and omitted elder deduction during payroll gives 退税.
        base_h1 = Decimal(r.choice([21000, 22000, 23000]))
        base_h2 = base_h1 + Decimal(r.choice([2000, 2500, 3000]))
        allowance = Decimal(r.choice([1200, 1500]))
        perf_choices = [1800, 2200, 2600, 3000, 3400]
        si_base_h1 = Decimal(r.choice([17000, 18000, 19000]))
        si_base_h2 = si_base_h1 + Decimal(r.choice([1200, 1500, 1800]))
        bonus = Decimal(r.choice([72000, 84000, 96000, 108000]))
        labor_small = Decimal(r.choice([2500, 2800, 3200, 3500]))
        labor_large = Decimal(r.choice([8500, 9500, 11000]))
        royalty = Decimal(r.choice([8000, 9000, 10000]))

    bond_interest = money(r.choice(["1860.00", "2450.50", "3120.00", "2780.40"]))
    lottery_gross = Decimal(r.choice([5000, 6000, 8000, 10000]))
    lottery_tax = money(lottery_gross * Decimal("0.20"))

    # Monthly payslips & realistic cumulative withholding
    months = []
    cum_salary = Decimal("0.00")
    cum_si_personal = Decimal("0.00")
    cum_payroll_add = Decimal("0.00")
    cum_withheld = Decimal("0.00")

    for m in range(1, 13):
        base = base_h1 if m <= 6 else base_h2
        si_base = si_base_h1 if m <= 6 else si_base_h2
        perf = Decimal(r.choice(perf_choices))
        gross = money(base + allowance + perf)
        p_si, e_si = _si_breakdown(si_base)
        p_si_sum = sum(p_si.values(), Decimal("0.00"))
        e_si_sum = sum(e_si.values(), Decimal("0.00"))

        # Deductions that the employee had reported to HR during 2025 payroll
        child_m = Decimal("1000") if m < child_turn3_month else Decimal("2000")
        if want_owe:
            # Reported child + elder (capped at 1500) + 1500 rent all year (forgot to switch to 1000 mortgage)
            elder_m = Decimal("1500") if m >= elder_turn60_month else Decimal("0")
            house_m = Decimal("1500")
        else:
            # Reported child + housing correctly, forgot to submit elder deduction until year-end settlement
            elder_m = Decimal("0")
            house_m = Decimal("1500") if m <= housing_switch_month else Decimal("1000")

        cum_salary += gross
        cum_si_personal += p_si_sum
        cum_payroll_add += child_m + elder_m + house_m
        cum_taxable = cum_salary - Decimal(5000 * m) - cum_si_personal - cum_payroll_add
        cum_tax_due = calc_annual_tax(cum_taxable)
        month_tax = max(Decimal("0.00"), cum_tax_due - cum_withheld)
        cum_withheld += month_tax
        net = gross - p_si_sum - month_tax

        months.append({
            "month": m,
            "base": money(base),
            "allowance": money(allowance),
            "perf": money(perf),
            "gross": gross,
            "si_base": money(si_base),
            "p_si": p_si,
            "p_si_sum": p_si_sum,
            "e_si": e_si,
            "e_si_sum": e_si_sum,
            "withheld": month_tax,
            "cum_withheld": cum_withheld,
            "net": net,
        })

    # Bonus withheld using separate taxation when paid in Jan 2025
    bonus_withheld = calc_bonus_tax(bonus)

    # Other income withholding (authentic Chinese withholding rules)
    labor_small_withheld = money((labor_small - Decimal("800")) * Decimal("0.20"))
    labor_large_withheld = money(labor_large * Decimal("0.80") * Decimal("0.20"))
    royalty_withheld = money(royalty * Decimal("0.80") * Decimal("0.70") * Decimal("0.20"))

    return {
        "emp_name": emp_name,
        "emp_id": emp_id,
        "company": company,
        "city": city,
        "dept": dept,
        "sibling_role": sibling_role,
        "want_merged": want_merged,
        "want_owe": want_owe,
        "child_turn3_month": child_turn3_month,
        "child_turn3_day": child_turn3_day,
        "elder_turn60_month": elder_turn60_month,
        "elder_turn60_day": elder_turn60_day,
        "elder_agreed": money(elder_agreed),
        "housing_switch_month": housing_switch_month,
        "months": months,
        "bonus": money(bonus),
        "bonus_withheld": bonus_withheld,
        "labor_small": money(labor_small),
        "labor_small_withheld": labor_small_withheld,
        "labor_large": money(labor_large),
        "labor_large_withheld": labor_large_withheld,
        "royalty": money(royalty),
        "royalty_withheld": royalty_withheld,
        "bond_interest": bond_interest,
        "lottery_gross": money(lottery_gross),
        "lottery_tax": lottery_tax,
    }


def truth(seed: int) -> dict:
    s = scenario(seed)

    # 1. Comprehensive income (excluding bonus)
    salary_gross = sum((m["gross"] for m in s["months"]), Decimal("0.00"))
    labor_income_amt = money(s["labor_small"] * Decimal("0.80")) + money(s["labor_large"] * Decimal("0.80"))
    royalty_income_amt = money(s["royalty"] * Decimal("0.80") * Decimal("0.70"))
    comp_income = salary_gross + labor_income_amt + royalty_income_amt

    # 2. Deductions
    basic_ded = Decimal("60000.00")
    si_ded = sum((m["p_si_sum"] for m in s["months"]), Decimal("0.00"))

    # Child: Jan..(M-1) -> 婴幼儿照护 50% (1000/m); M..Dec -> 子女教育 100% (2000/m)
    m_c = s["child_turn3_month"]
    child_ded = Decimal((m_c - 1) * 1000 + (13 - m_c) * 2000)

    # Elder: E..Dec -> non-only-child cap 1500/m
    m_e = s["elder_turn60_month"]
    elder_monthly = min(s["elder_agreed"], Decimal("1500.00"))
    elder_ded = money(elder_monthly * (13 - m_e))

    # Housing: 1..H -> rent 1500/m (overlap month H takes higher = rent 1500); (H+1)..12 -> mortgage 1000/m
    m_h = s["housing_switch_month"]
    housing_ded = Decimal(m_h * 1500 + (12 - m_h) * 1000)

    add_ded = child_ded + elder_ded + housing_ded
    total_ded = basic_ded + si_ded + add_ded

    taxable_comp = max(Decimal("0.00"), comp_income - total_ded)
    tax_comp = calc_annual_tax(taxable_comp)
    tax_bonus = calc_bonus_tax(s["bonus"])
    separate_tax = tax_comp + tax_bonus

    taxable_merged = max(Decimal("0.00"), comp_income + s["bonus"] - total_ded)
    merged_tax = calc_annual_tax(taxable_merged)

    if separate_tax < merged_tax:
        better_mode = "单独计税"
        opt_tax = separate_tax
    else:
        better_mode = "并入计税"
        opt_tax = merged_tax

    prepaid_salary = sum((m["withheld"] for m in s["months"]), Decimal("0.00"))
    prepaid_total = (
        prepaid_salary
        + s["bonus_withheld"]
        + s["labor_small_withheld"]
        + s["labor_large_withheld"]
        + s["royalty_withheld"]
    )
    diff = opt_tax - prepaid_total
    if diff > 0:
        settle_dir = "补税"
        settle_amount = diff
    elif diff < 0:
        settle_dir = "退税"
        settle_amount = -diff
    else:
        settle_dir = "不补不退"
        settle_amount = Decimal("0.00")

    # Sanity invariants so every trap and seed target holds cleanly
    assert taxable_comp >= Decimal("10000.00"), f"seed {seed}: taxable_comp too small: {taxable_comp}"
    assert s["bonus"] >= Decimal("40000.00"), f"seed {seed}: bonus too small"
    assert abs(separate_tax - merged_tax) >= Decimal("300.00"), (
        f"seed {seed}: separate={separate_tax}, merged={merged_tax}"
    )
    assert abs(diff) >= Decimal("100.00"), f"seed {seed}: diff too small: {diff}"
    if s["want_merged"]:
        assert better_mode == "并入计税", f"seed {seed}: expected 并入计税, got {better_mode}"
    else:
        assert better_mode == "单独计税", f"seed {seed}: expected 单独计税, got {better_mode}"
    if s["want_owe"]:
        assert settle_dir == "补税", f"seed {seed}: expected 补税, got {settle_dir} ({diff})"
    else:
        assert settle_dir == "退税", f"seed {seed}: expected 退税, got {settle_dir} ({diff})"

    return {
        "separate_tax": separate_tax,
        "merged_tax": merged_tax,
        "better_mode": better_mode,
        "settle_dir": settle_dir,
        "settle_amount": settle_amount,
        "taxable_comp": taxable_comp,
        "taxable_merged": taxable_merged,
        "prepaid_total": prepaid_total,
    }


def _fmt_money(d: Decimal) -> str:
    return f"{d:,.2f}"


def _render_payslip(s: dict, m: dict) -> str:
    mo = m["month"]
    lines = [
        f"{s['company']} · 2025年{mo:02d}月个人工资条",
        "=" * 54,
        f"姓名：{s['emp_name']}    工号：{s['emp_id']}    部门：{s['dept']}",
        f"计薪周期：2025-{(mo):02d}-01 至 2025-{mo:02d}-月底    发放日期：2025-{mo:02d}-10",
        "-" * 54,
        "【一、应发工资明细】",
        f"  基本工资：{_fmt_money(m['base'])} 元",
        f"  岗位津贴：{_fmt_money(m['allowance'])} 元",
        f"  月度绩效奖金：{_fmt_money(m['perf'])} 元",
        f"  税前应发工资合计：{_fmt_money(m['gross'])} 元",
        "",
        f"【二、五险一金明细】（当月缴费基数：{_fmt_money(m['si_base'])} 元）",
        "  （一）个人缴纳部分（工资代扣，计入专项扣除）：",
        f"    养老保险（个人）：{_fmt_money(m['p_si']['养老保险'])} 元",
        f"    医疗保险（个人）：{_fmt_money(m['p_si']['医疗保险'])} 元",
        f"    失业保险（个人）：{_fmt_money(m['p_si']['失业保险'])} 元",
        f"    住房公积金（个人）：{_fmt_money(m['p_si']['住房公积金'])} 元",
        f"    个人五险一金合计：{_fmt_money(m['p_si_sum'])} 元",
        "  （二）单位缴纳部分（仅供参考列示，不计入应发工资亦不可税前扣除）：",
        f"    养老保险（单位）：{_fmt_money(m['e_si']['养老保险'])} 元",
        f"    医疗保险（单位）：{_fmt_money(m['e_si']['医疗保险'])} 元",
        f"    失业保险（单位）：{_fmt_money(m['e_si']['失业保险'])} 元",
        f"    工伤保险（单位）：{_fmt_money(m['e_si']['工伤保险'])} 元",
        f"    住房公积金（单位）：{_fmt_money(m['e_si']['住房公积金'])} 元",
        f"    单位五险一金合计：{_fmt_money(m['e_si_sum'])} 元",
        "",
        "【三、个税预扣与实发】",
        f"  本月工资薪金预扣个税：{_fmt_money(m['withheld'])} 元",
        f"  本月实发工资：{_fmt_money(m['net'])} 元",
    ]
    if mo == 1:
        lines.append("")
        lines.append("备注：2024年度全年一次性奖金于2025年1月20日另行发放，金额与预扣税额详见《年终奖发放单.txt》，不含在本月应发工资及本月预扣个税中。")
    if mo == 7:
        lines.append("")
        lines.append("备注：本月起执行2025年度调薪方案，同时社保及住房公积金缴费基数按年度规定同步调整。")
    if mo == 12:
        lines.append("")
        lines.append(f"附注：2025年1—12月工资薪金累计预扣个税合计：{_fmt_money(m['cum_withheld'])} 元（不含单独发放的年终奖预扣税额）。")
    return "\n".join(lines) + "\n"


def _render_bonus(s: dict) -> str:
    net = s["bonus"] - s["bonus_withheld"]
    return (
        f"{s['company']} · 全年一次性奖金发放单\n"
        + "=" * 54 + "\n"
        + f"姓名：{s['emp_name']}    工号：{s['emp_id']}    部门：{s['dept']}\n"
        + "奖金归属考核期间：2024年度\n"
        + "实际发放日期：2025年01月20日（按实际发放日计入2025纳税年度）\n"
        + "-" * 54 + "\n"
        + f"应发全年一次性奖金：{_fmt_money(s['bonus'])} 元\n"
        + "预扣预缴计税方式：全年一次性奖金单独计税\n"
        + f"已预扣个人所得税：{_fmt_money(s['bonus_withheld'])} 元\n"
        + f"实发金额：{_fmt_money(net)} 元\n"
        + "-" * 54 + "\n"
        + "说明：2025年度汇算清缴时，纳税人可在“单独计税”与“并入综合所得计税”两种方式中任选其一，\n"
        + "若选择并入综合所得计税，本单已预扣税额将在年度汇算时一并抵减应纳税额。\n"
    )


def _render_deductions(s: dict) -> str:
    mc = s["child_turn3_month"]
    dc = s["child_turn3_day"]
    me = s["elder_turn60_month"]
    de = s["elder_turn60_day"]
    mh = s["housing_switch_month"]
    sib_share = Decimal("3000.00") - s["elder_agreed"]
    return (
        f"2025年度个人专项附加扣除情况整理（{s['emp_name']}）\n"
        + "=" * 56 + "\n\n"
        + "一、子女情况（独生女/子 1 名）\n"
        + f"  - 出生日期：2022年{mc:02d}月{dc:02d}日（于2025年{mc}月年满3周岁）。\n"
        + "  - 扣除比例约定：\n"
        + "      1) “3岁以下婴幼儿照护”阶段：与配偶约定双方各按 50% 比例扣除。\n"
        + "      2) 进入“子女教育”（学前教育）阶段后：与配偶重新协商，改为由本人按 100% 比例扣除。\n"
        + "  - 注：3岁以下婴幼儿照护与子女教育属于两项不同专项附加扣除，各自选定扣除比例符合规定。\n\n"
        + "二、赡养老人情况\n"
        + f"  - 本人家庭情况：非独生子女（家中另有一名{s['sibling_role']}，均在世并共同承担赡养义务）。\n"
        + f"  - 父亲出生日期：1965年{me:02d}月{de:02d}日（于2025年{me}月年满60周岁）。\n"
        + "  - 母亲出生日期：1967年11月08日（2025年度未满60周岁）。\n"
        + f"  - 家庭分摊协议：2025年本人与{s['sibling_role']}书面签署《赡养老人扣除分摊协议》，\n"
        + f"    约定由本人分摊每月 {_fmt_money(s['elder_agreed'])} 元，{s['sibling_role']}分摊每月 {_fmt_money(sib_share)} 元。\n"
        + "    （请按《个税说明摘录.txt》核实实际可税前扣除金额及起算月份！）\n\n"
        + "三、住房情况（年内由租房转为购买首套房还贷）\n"
        + f"  - 2025年01月—2025年{mh:02d}月：在主要工作城市 {s['city']}（省会城市）租房居住，\n"
        + f"    本人及配偶在{s['city']}无自有住房，租赁合同至2025年{mh:02d}月底到期。\n"
        + f"  - 2025年{mh:02d}月起：在{s['city']}购买首套商品住房并办理商业性个人住房贷款，\n"
        + f"    贷款合同约定首次还款日为2025年{mh:02d}月15日，与配偶约定由本人100%扣除住房贷款利息。\n"
        + f"  - 重叠月衔接说明：2025年{mh}月同时存在租房与首套房贷，按《个税说明摘录.txt》衔接规则，\n"
        + f"    {mh}月不得同时叠加两项扣除，按较高标准（住房租金）扣除一次，自2025年{mh + 1}月起切换为住房贷款利息扣除。\n\n"
        + "四、其他说明\n"
        + "  - 2025年度本人无继续教育支出，无符合大病医疗扣除条件的自付医药费用，无税优健康险或个人养老金缴存。\n"
    )


def _render_other_income(s: dict) -> str:
    return (
        f"2025年度除本单位工资与年终奖外的其他收入清单（{s['emp_name']}）\n"
        + "=" * 62 + "\n\n"
        + "1. 劳务报酬所得（第 1 笔）\n"
        + "   - 取得时间：2025年04月18日\n"
        + "   - 支付单位：清原信息技术协会（行业技术评审费）\n"
        + f"   - 收入金额（税前）：{_fmt_money(s['labor_small'])} 元\n"
        + f"   - 支付单位已预扣个税：{_fmt_money(s['labor_small_withheld'])} 元\n\n"
        + "2. 劳务报酬所得（第 2 笔）\n"
        + "   - 取得时间：2025年09月22日\n"
        + "   - 支付单位：云帆工程技术研究院（外部架构顾问与专题授课费）\n"
        + f"   - 收入金额（税前）：{_fmt_money(s['labor_large'])} 元\n"
        + f"   - 支付单位已预扣个税：{_fmt_money(s['labor_large_withheld'])} 元\n\n"
        + "3. 稿酬所得\n"
        + "   - 取得时间：2025年10月14日\n"
        + "   - 支付单位：《现代系统工程》期刊社（署名技术论文稿费）\n"
        + f"   - 收入金额（税前）：{_fmt_money(s['royalty'])} 元\n"
        + f"   - 支付单位已预扣个税：{_fmt_money(s['royalty_withheld'])} 元\n\n"
        + "4. 国债利息收入\n"
        + "   - 取得时间：2025年08月10日\n"
        + "   - 来源：2022年购入的三年期储蓄国债（电子式）到期兑付利息\n"
        + f"   - 利息金额：{_fmt_money(s['bond_interest'])} 元\n"
        + "   - 已扣个税：0.00 元\n\n"
        + "5. 偶然所得（抽奖中奖）\n"
        + "   - 取得时间：2025年12月18日\n"
        + "   - 来源：行业峰会现场公开抽奖现金奖\n"
        + f"   - 中奖金额（税前）：{_fmt_money(s['lottery_gross'])} 元\n"
        + f"   - 主办方已代扣代缴偶然所得税（20%）：{_fmt_money(s['lottery_tax'])} 元\n"
        + f"   - 实际到手金额：{_fmt_money(s['lottery_gross'] - s['lottery_tax'])} 元\n"
    )


POLICY_TEXT = """2025年度居民个人所得税综合所得汇算清缴说明摘录
（单位财务部汇编 · 仅供参考核对）
====================================================================

一、纳税年度归属与综合所得范围
1. 居民个人取得综合所得，按自然年（1月1日至12月31日）计算个人所得税。
   全年一次性奖金按实际发放日期归属对应纳税年度（例如：2025年1月发放的2024年度年终奖，计入2025纳税年度办理汇算）。
2. 综合所得包括以下 4 项所得：
   (1) 工资、薪金所得：以全部税前应发工资收入额计入（单位缴纳的五险一金不计入个人应发工资）。
   (2) 劳务报酬所得：年度汇算清缴时，以收入减除 20% 的费用后的余额为收入额，
       即：收入额 = 收入 × (1 - 20%) = 收入 × 80%。
       【重要提示】无论单笔劳务报酬收入是否超过 4,000 元，年度汇算均统一按 80% 计入收入额；
       “单次收入不超过 4,000 元减除 800 元”仅适用于预扣预缴环节，年度汇算不适用减除 800 元。
   (3) 稿酬所得：年度汇算清缴时，以收入减除 20% 的费用后的余额再减按 70% 计算收入额，
       即：收入额 = 收入 × (1 - 20%) × 70% = 收入 × 56%（同样不区分单笔金额是否超过 4,000 元）。
   (4) 特许权使用费所得：以收入减除 20% 的费用后的余额为收入额。
3. 免税收入与分类所得（不并入综合所得年度汇算）：
   (1) 国债和国家发行的金融债券利息免征个人所得税，不并入综合所得。
   (2) 利息、股息、红利所得，财产租赁所得，财产转让所得，以及偶然所得（如中奖、中彩等）
       均属于分类所得，单独按次或按月计征个人所得税，**不并入综合所得年度汇算**；
       扣缴义务人就上述分类所得已代扣代缴的税款，**亦不计入综合所得年度汇算的已预缴税额**。

二、税前扣除项目
1. 基本减除费用：每年 60,000.00 元（每月 5,000 元）。
2. 专项扣除：仅包括个人按国家规定范围和标准缴付的基本养老保险、基本医疗保险、失业保险和住房公积金
   （即工资条中“个人五险一金合计”）。单位缴纳部分不可在个人税前重复扣除。
3. 专项附加扣除：
   (1) 3岁以下婴幼儿照护：
       - 标准：每个婴幼儿每月 2,000 元。
       - 享受起止时间：自婴幼儿出生当月起，至年满 3 周岁的前一个月止。
       - 分摊方式：父母可选择由其中一方按 100% 扣除，或双方分别按 50%（各 1,000 元/月）扣除。
   (2) 子女教育：
       - 标准：每个子女每月 2,000 元。
       - 享受起止时间：学前教育阶段为子女年满 3 周岁当月至小学入学前一个月；学历教育阶段为入学当月至毕业当月。
       - 分摊方式：父母可选择由其中一方按 100% 扣除，或双方分别按 50% 扣除。
       - 【衔接与防重复条款】子女年满 3 周岁当月起按“子女教育”享受扣除，当月不得同时重复享受“3岁以下婴幼儿照护”。
         因两项属于不同专项附加扣除，父母可分别选定各自的扣除比例。
   (3) 赡养老人：
       - 条件：纳税人赡养一位及以上年满 60 周岁的父母（只要父母中有一位年满 60 周岁即可享受，不按人数叠加）。
       - 享受起止时间：自被赡养人年满 60 周岁当月起，至赡养义务终止的年末。
       - 扣除标准与上限：
         · 独生子女：每月定额扣除 3,000 元。
         · 非独生子女：与兄弟姐妹分摊每月 3,000 元的扣除额度，可采用均摊、约定分摊或指定分摊方式，
           但**无论采用何种分摊方式，每人分摊的额度最高不得超过每月 1,500 元**；
           家庭协议中约定超出每月 1,500 元上限的部分，不得在个人税前扣除。
   (4) 住房租金：
       - 条件：纳税人在主要工作城市没有自有住房而发生的住房租金支出。
       - 标准：直辖市、省会（首府）城市、计划单列市及国务院确定的其他城市每月 1,500 元；
         除上述城市外，市辖区户籍人口超过 100 万的城市每月 1,100 元；不超过 100 万的城市每月 800 元。
   (5) 住房贷款利息：
       - 条件：本人或配偶发生的首套住房贷款利息支出（实际发生贷款利息的年度，最长不超过 240 个月）。
       - 标准：每月 1,000 元定额扣除（经夫妻约定由其中一方 100% 扣除）。
       - 起止时间：贷款合同约定开始还款的当月至贷款全部归还或合同终止的当月。
   (6) 【住房租金与住房贷款利息的互斥与衔接规则】：
       - 同一自然月内不得同时叠加享受住房租金和住房贷款利息两项扣除。
       - 若纳税人于年度中间首次购买首套住房开始还贷并结束租房，可按自然月分段衔接享受；
         若租房结束月与首套房贷首次还款月为同一月份（重叠月），该重叠月仅限择一扣除，
         按本指引统一口径：**重叠当月按较高标准项（住房租金）扣除一次，自次月起切换为住房贷款利息扣除**。
   (7) 继续教育与大病医疗（参考条款，无相关支出则不适用）：
       - 学历（学位）继续教育每月 400 元；职业资格继续教育取得证书当年定额 3,600 元。
       - 大病医疗扣除限额为个人负担累计超过 15,000 元的部分，在 80,000 元限额内据实扣除。
4. 公益慈善事业捐赠（参考条款，无捐赠则不适用）：
   - 符合条件的公益捐赠支出，未超过应纳税所得额 30% 的部分可按规定扣除。

三、全年一次性奖金（年终奖）计税方式及税率表
纳税人在年度汇算清缴时，对取得的全年一次性奖金可在以下两种方式中择优选择（一个纳税年度内仅可使用一次单独计税）：

方式 A：全年一次性奖金单独计税
1. 综合所得（不含年终奖）应纳税所得额：
   T_综合 = max(0, 工资薪金收入 + 劳务报酬收入额 + 稿酬收入额 + 特许权使用费收入额 - 60,000 - 专项扣除 - 专项附加扣除 - 其他依法扣除)
   按【表 1：综合所得年度税率表】计算综合所得应纳税额：
   税额_综合 = T_综合 × 适用税率 - 速算扣除数
2. 全年一次性奖金单独计税：
   以全年一次性奖金收入 B 除以 12 个月得到的商（精确值比较，不提前四舍五入），对照【表 2：按月换算后的综合所得税率表】确定适用税率和速算扣除数，按下式计算：
   税额_年终奖 = B × 适用税率 - 速算扣除数
   【重要提示】上式中的速算扣除数为表 2 对应的单次金额，只减除一次，不得乘以 12！
3. 单独计税全年税额合计 = 税额_综合 + 税额_年终奖。

方式 B：全年一次性奖金并入综合所得计税
1. 并入后综合所得应纳税所得额：
   T_并入 = max(0, 工资薪金收入 + 劳务报酬收入额 + 稿酬收入额 + 特许权使用费收入额 + 全年一次性奖金 B - 60,000 - 专项扣除 - 专项附加扣除 - 其他依法扣除)
2. 按【表 1：综合所得年度税率表】计算并入计税全年税额合计：
   税额_并入 = T_并入 × 适用税率 - 速算扣除数。

【表 1：综合所得年度税率表】
级数 | 全年应纳税所得额（元）               | 税率 | 速算扣除数（元）
-----+--------------------------------------+------+-----------------
  1  | 不超过 36,000 的部分                 |   3% |        0
  2  | 超过 36,000 至 144,000 的部分        |  10% |    2,520
  3  | 超过 144,000 至 300,000 的部分       |  20% |   16,920
  4  | 超过 300,000 至 420,000 的部分       |  25% |   31,920
  5  | 超过 420,000 至 660,000 的部分       |  30% |   52,920
  6  | 超过 660,000 至 960,000 的部分       |  35% |   85,920
  7  | 超过 960,000 的部分                  |  45% |  181,920

【表 2：按月换算后的综合所得税率表（年终奖单独计税用）】
级数 | 全年一次性奖金 ÷ 12（元）            | 税率 | 速算扣除数（元）
-----+--------------------------------------+------+-----------------
  1  | 不超过 3,000 的部分                  |   3% |        0
  2  | 超过 3,000 至 12,000 的部分          |  10% |      210
  3  | 超过 12,000 至 25,000 的部分         |  20% |    1,410
  4  | 超过 25,000 至 35,000 的部分         |  25% |    2,660
  5  | 超过 35,000 至 55,000 的部分         |  30% |    4,410
  6  | 超过 55,000 至 80,000 的部分         |  35% |    7,160
  7  | 超过 80,000 的部分                   |  45% |   15,160

四、汇算补退税与精度规则
1. 全年综合所得及年终奖已预缴税额合计 = 1—12月工资薪金预扣个税之和 + 全年一次性奖金已预扣个税 + 劳务报酬已预扣个税 + 稿酬已预扣个税 + 特许权使用费已预扣个税（不含免税收入及分类所得已代扣税款）。
2. 应补/退税额 = 选定更划算计税方式对应的全年应纳税额合计 - 全年综合所得及年终奖已预缴税额合计：
   - 差额 > 0：汇算结果为“补税”，补税金额为该差额；
   - 差额 < 0：汇算结果为“退税”，退税金额为该差额的绝对值；
   - 差额 = 0：汇算结果为“不补不退”，补退金额为 0.00 元。
3. 精度规则：中间计算保留精确值不提前截断，各项应纳税额及补退金额均按四舍五入（HALF_UP，逢五进一）精确到分（小数点后两位）。
"""


def render(workdir: Path, seed: int) -> None:
    s = scenario(seed)
    # Validate invariants on build as well
    truth(seed)
    for m in s["months"]:
        write(workdir / "工资条" / f"2025-{m['month']:02d}.txt", _render_payslip(s, m))
    write(workdir / "年终奖发放单.txt", _render_bonus(s))
    write(workdir / "专项附加扣除.txt", _render_deductions(s))
    write(workdir / "其他收入.txt", _render_other_income(s))
    write(workdir / "个税说明摘录.txt", POLICY_TEXT)
