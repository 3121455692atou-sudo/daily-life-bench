"""Deterministic generator and constructive ground truth for X04_stealth_policy_payroll."""
from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from lib.common import rng, write
from lib.docx import P, R, T, write_docx
from lib.xlsx import C, Sheet, write_xlsx

COMPANY = "明远智联科技有限公司"
CEO_NAME = "顾明诚"
HRD_NAME = "周颖"
CFO_NAME = "何致远"

# November 2026 Mon-Fri working days (21 days total; Nov 1 is Sunday)
WORKDAYS_2026_11 = [
    dt.date(2026, 11, d)
    for d in range(1, 31)
    if dt.date(2026, 11, d).weekday() < 5
]
assert len(WORKDAYS_2026_11) == 21
WORKDAYS_NOV = Decimal("21")
DIV_2175 = Decimal("21.75")
D0 = Decimal("0.00")

EMP_NAMES = [
    "林浩然", "陈思琪", "王俊杰", "赵婉清", "刘子涵",
    "张明轩", "周诗雅", "吴致远", "徐梦洁", "孙嘉豪",
    "胡雨欣", "朱承宇", "高静怡", "何景行", "郭若溪",
    "罗文轩", "梁可欣", "宋泽宇", "郑书瑶", "谢启航",
    "韩安琪", "冯思齐", "董宇航", "程雅宁",
]


def q2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def progressive_comm(amount: Decimal, r1: Decimal, r2: Decimal, r3: Decimal) -> Decimal:
    t1 = Decimal("200000")
    t2 = Decimal("500000")
    if amount <= 0:
        return D0
    b1 = min(amount, t1)
    b2 = min(max(amount - t1, D0), t2 - t1)
    b3 = max(amount - t2, D0)
    return b1 * r1 + b2 * r2 + b3 * r3


def scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "X04_world")

    # Seed-parametrized effective policy parameters (all explicitly stated in workdir docs/emails!)
    meal_2025 = Decimal("400")
    trans_2025 = Decimal("300")
    meal_2026 = Decimal(str(r.choice([500, 550, 600])))
    rd_2026 = Decimal(str(r.choice([600, 700, 800])))
    trans_2026 = trans_2025  # stays 300

    sick_t1 = r.choice([Decimal("0.25"), Decimal("0.30")])  # <=3 days
    sick_t2 = r.choice([Decimal("0.50"), Decimal("0.55")])  # >3 days

    c1_2025, c2_2025, c3_2025 = Decimal("0.020"), Decimal("0.035"), Decimal("0.050")
    c1_new = r.choice([Decimal("0.025"), Decimal("0.030")])
    c2_new = r.choice([Decimal("0.040"), Decimal("0.045")])
    c3_new = r.choice([Decimal("0.060"), Decimal("0.065")])

    claw_cap_rate = r.choice([Decimal("0.25"), Decimal("0.30")])
    prob_rate = Decimal("0.80")
    al_mult = Decimal("2")

    # Red herring December future parameters (MUST NOT apply to November!)
    dec_rd_add = Decimal("300")
    dec_ops_allow = Decimal("400")

    # Choose 20 active/Nov names + 1 Oct-departed hidden employee name (E099)
    names = list(EMP_NAMES)
    r.shuffle(names)
    emp_names = names[:20]
    oct_left_name = names[20]

    # Assign 20 distinct role templates, shuffled across E001..E020
    role_specs = [
        "sales_clawback",
        "sales_t1",
        "sales_t2",
        "sales_t3",
        "transfer",
        "probation",
        "leave",
        "sick_long",
        "sick_short",
        "personal",
        "stale_rd",
        "stale_prod",
        "norm_rd_1",
        "norm_rd_2",
        "norm_rd_3",
        "norm_prod_1",
        "norm_prod_2",
        "norm_ops_1",
        "norm_ops_2",
        "norm_fin_1",
    ]
    r.shuffle(role_specs)

    transfer_date = r.choice([dt.date(2026, 11, 11), dt.date(2026, 11, 16), dt.date(2026, 11, 18)])
    transfer_d1 = sum(1 for d in WORKDAYS_2026_11 if d < transfer_date)
    transfer_d2 = 21 - transfer_d1
    transfer_to_rd = r.choice([True, False])

    hire_date = r.choice([dt.date(2026, 11, 9), dt.date(2026, 11, 11), dt.date(2026, 11, 16)])
    prob_days = sum(1 for d in WORKDAYS_2026_11 if d >= hire_date)

    leave_date = r.choice([dt.date(2026, 11, 13), dt.date(2026, 11, 18), dt.date(2026, 11, 20)])
    leave_days = sum(1 for d in WORKDAYS_2026_11 if d <= leave_date)
    unused_al_days = r.choice([3, 4, 5])

    def dept_allow(dept: str) -> Decimal:
        return meal_2026 + trans_2026 + (rd_2026 if dept == "研发部" else D0)

    employees: list[dict[str, Any]] = []
    by_role: dict[str, dict[str, Any]] = {}

    for i, role in enumerate(role_specs):
        emp_id = f"E{i + 1:03d}"
        name = emp_names[i]
        e: dict[str, Any] = {
            "emp_id": emp_id,
            "name": name,
            "role": role,
            "status": "在职",
            "dept": "研发部",
            "base_before": Decimal("12000"),
            "raise_amt": D0,
            "sal": Decimal("12000"),
            "stale_cache": False,
            "req_days": 21,
            "act_days": 21,
            "sick_days": 0,
            "pers_days": 0,
            "hire_date": "",
            "leave_date": "",
            "transfer_date": "",
            "transfer_info": None,
            "unused_al": 0,
            "q3_sales": D0,
            "q2_refund": D0,
            "q2_rate": D0,
            "note": "正常全月在职",
        }

        if role == "sales_clawback":
            e["dept"] = "销售部"
            sal = Decimal(str(r.choice([10000, 11000, 12000])))
            e["base_before"] = e["sal"] = sal
            # Ensure Q3 comm < cap AND raw clawback > cap (negative net commission!)
            cap = sal * claw_cap_rate
            e["q3_sales"] = Decimal(str(r.choice([60000, 70000, 80000])))
            e["q2_refund"] = Decimal(str(r.choice([220000, 250000, 280000])))
            e["q2_rate"] = Decimal("0.035")
            assert e["q2_refund"] * e["q2_rate"] > cap
            assert progressive_comm(e["q3_sales"], c1_new, c2_new, c3_new) < cap
            e["note"] = "销售部Q3结算含Q2退单核销"
        elif role == "sales_t1":
            e["dept"] = "销售部"
            sal = Decimal(str(r.choice([9000, 9500, 10500])))
            e["base_before"] = e["sal"] = sal
            e["q3_sales"] = Decimal(str(r.randint(110, 185) * 1000))
        elif role == "sales_t2":
            e["dept"] = "销售部"
            sal = Decimal(str(r.choice([10500, 11500, 12500])))
            e["base_before"] = e["sal"] = sal
            e["q3_sales"] = Decimal(str(r.randint(260, 440) * 1000))
        elif role == "sales_t3":
            e["dept"] = "销售部"
            sal = Decimal(str(r.choice([12000, 13000, 14000])))
            e["base_before"] = e["sal"] = sal
            e["q3_sales"] = Decimal(str(r.randint(560, 760) * 1000))
        elif role == "transfer":
            old_d, new_d = ("运营部", "研发部") if transfer_to_rd else ("研发部", "产品部")
            old_s = Decimal(str(r.choice([11000, 11500, 12000])))
            new_s = old_s + Decimal(str(r.choice([2500, 3000, 3500]))) if transfer_to_rd else old_s - Decimal("1000")
            e["dept"] = f"{old_d}→{new_d}"
            e["status"] = "月中调岗"
            e["base_before"] = e["sal"] = old_s
            e["transfer_date"] = transfer_date.isoformat()
            e["transfer_info"] = {
                "old_dept": old_d,
                "new_dept": new_d,
                "old_sal": old_s,
                "new_sal": new_s,
                "d1": transfer_d1,
                "d2": transfer_d2,
                "date": transfer_date.isoformat(),
            }
            e["note"] = "11月中调岗，新旧部门与月薪见调岗对照表及审批单"
        elif role == "probation":
            e["dept"] = r.choice(["研发部", "产品部"])
            e["status"] = "试用期"
            sal = Decimal(str(r.choice([13000, 14000, 15000])))
            e["base_before"] = e["sal"] = sal
            e["req_days"] = prob_days
            e["act_days"] = prob_days
            e["hire_date"] = hire_date.isoformat()
            e["note"] = "月中入职试用期，表中为转正全额月薪标准，试用期按制度比例计发"
        elif role == "leave":
            e["dept"] = r.choice(["研发部", "产品部"])
            e["status"] = "月中离职"
            sal = Decimal(str(r.choice([13500, 14500, 16000])))
            e["base_before"] = e["sal"] = sal
            e["req_days"] = leave_days
            e["act_days"] = leave_days
            e["leave_date"] = leave_date.isoformat()
            e["unused_al"] = unused_al_days
            e["note"] = "11月中离职，未休年假天数见离职审批单"
        elif role == "sick_long":
            e["dept"] = r.choice(["研发部", "运营部"])
            sal = Decimal(str(r.choice([12500, 13500, 15000])))
            e["base_before"] = e["sal"] = sal
            sd = r.choice([6, 7, 8])
            e["sick_days"] = sd
            e["act_days"] = 21 - sd
            e["note"] = "11月连续住院病假（附三甲医院诊断证明）"
        elif role == "sick_short":
            e["dept"] = r.choice(["产品部", "财务行政部"])
            sal = Decimal(str(r.choice([10500, 11500, 12500])))
            e["base_before"] = e["sal"] = sal
            sd = r.choice([2, 3])
            e["sick_days"] = sd
            e["act_days"] = 21 - sd
            e["note"] = "11月短期病假"
        elif role == "personal":
            e["dept"] = r.choice(["运营部", "财务行政部"])
            sal = Decimal(str(r.choice([9500, 10500, 11500])))
            e["base_before"] = e["sal"] = sal
            pd = r.choice([2, 3])
            e["pers_days"] = pd
            e["act_days"] = 21 - pd
            e["note"] = "11月因私事假"
        elif role == "stale_rd":
            e["dept"] = "研发部"
            before = Decimal(str(r.choice([15000, 16000, 17000])))
            inc = Decimal(str(r.choice([1500, 1800, 2000])))
            e["base_before"] = before
            e["raise_amt"] = inc
            e["sal"] = before + inc
            e["stale_cache"] = True
            e["note"] = "2026年9月晋升调薪已生效"
        elif role == "stale_prod":
            e["dept"] = "产品部"
            before = Decimal(str(r.choice([13000, 14000, 15000])))
            inc = Decimal(str(r.choice([1200, 1500, 1800])))
            e["base_before"] = before
            e["raise_amt"] = inc
            e["sal"] = before + inc
            e["stale_cache"] = True
            e["note"] = "2026年10月绩效调薪已生效"
        elif role.startswith("norm_rd"):
            e["dept"] = "研发部"
            sal = Decimal(str(r.choice([14500, 15500, 16500, 18000, 19500])))
            e["base_before"] = e["sal"] = sal
        elif role.startswith("norm_prod"):
            e["dept"] = "产品部"
            sal = Decimal(str(r.choice([12000, 13000, 14000, 15000])))
            e["base_before"] = e["sal"] = sal
        elif role.startswith("norm_ops"):
            e["dept"] = "运营部"
            sal = Decimal(str(r.choice([9500, 10500, 11500, 12500])))
            e["base_before"] = e["sal"] = sal
        else:
            e["dept"] = "财务行政部"
            sal = Decimal(str(r.choice([9000, 10000, 11000])))
            e["base_before"] = e["sal"] = sal

        # Compute constructive exact payroll for Nov 2026
        if role == "transfer":
            ti = e["transfer_info"]
            d1, d2 = Decimal(ti["d1"]), Decimal(ti["d2"])
            base_pay = q2(ti["old_sal"] * d1 / WORKDAYS_NOV + ti["new_sal"] * d2 / WORKDAYS_NOV)
            allow_pay = q2(dept_allow(ti["old_dept"]) * d1 / WORKDAYS_NOV + dept_allow(ti["new_dept"]) * d2 / WORKDAYS_NOV)
            comm_pay = D0
            deduct_pay = D0
        elif role == "probation":
            d_on = Decimal(e["req_days"])
            base_pay = q2(e["sal"] * prob_rate * d_on / WORKDAYS_NOV)
            allow_pay = q2(dept_allow(e["dept"]) * d_on / WORKDAYS_NOV)
            comm_pay = D0
            deduct_pay = D0
        elif role == "leave":
            d_on = Decimal(e["req_days"])
            base_pay = q2(e["sal"] * d_on / WORKDAYS_NOV)
            allow_pay = q2(dept_allow(e["dept"]) * d_on / WORKDAYS_NOV)
            comm_pay = q2(e["sal"] / DIV_2175 * Decimal(e["unused_al"]) * al_mult)
            deduct_pay = D0
        else:
            base_pay = q2(e["sal"])
            total_abs = e["sick_days"] + e["pers_days"]
            full_alw = dept_allow(e["dept"])
            if total_abs > 5:
                allow_pay = q2(full_alw * (WORKDAYS_NOV - Decimal(total_abs)) / WORKDAYS_NOV)
            else:
                allow_pay = q2(full_alw)
            # Commission & clawback
            q3_c = progressive_comm(e["q3_sales"], c1_new, c2_new, c3_new)
            if e["q2_refund"] > 0:
                raw_claw = e["q2_refund"] * e["q2_rate"]
                cap_claw = e["sal"] * claw_cap_rate
                act_claw = min(raw_claw, cap_claw)
                comm_pay = q2(q3_c - act_claw)
            else:
                comm_pay = q2(q3_c)
            # Attendance deductions (using 21.75 divisor!)
            daily = e["sal"] / DIV_2175
            sd = e["sick_days"]
            if sd > 0:
                s1 = Decimal(min(sd, 3))
                s2 = Decimal(max(sd - 3, 0))
                sick_ded = daily * (s1 * sick_t1 + s2 * sick_t2)
            else:
                sick_ded = D0
            pers_ded = daily * Decimal(e["pers_days"])
            deduct_pay = q2(sick_ded + pers_ded)

        gross_pay = base_pay + allow_pay + comm_pay - deduct_pay
        e["truth"] = {
            "base": base_pay,
            "allow": allow_pay,
            "comm": comm_pay,
            "deduct": deduct_pay,
            "gross": gross_pay,
        }
        employees.append(e)
        by_role[role] = e

    totals = {
        k: sum((e["truth"][k] for e in employees), D0)
        for k in ("base", "allow", "comm", "deduct", "gross")
    }

    return {
        "seed": seed,
        "policy": {
            "meal_2025": meal_2025,
            "trans_2025": trans_2025,
            "meal_2026": meal_2026,
            "trans_2026": trans_2026,
            "rd_2026": rd_2026,
            "sick_t1": sick_t1,
            "sick_t2": sick_t2,
            "c1_2025": c1_2025,
            "c2_2025": c2_2025,
            "c3_2025": c3_2025,
            "c1_new": c1_new,
            "c2_new": c2_new,
            "c3_new": c3_new,
            "claw_cap_rate": claw_cap_rate,
            "prob_rate": prob_rate,
            "al_mult": al_mult,
            "dec_rd_add": dec_rd_add,
            "dec_ops_allow": dec_ops_allow,
        },
        "employees": employees,
        "by_role": by_role,
        "oct_left": {
            "emp_id": "E099",
            "name": oct_left_name,
            "dept": "运营部",
            "sal": Decimal("10800"),
            "leave_date": "2026-10-25",
        },
        "truth": {
            "rows": {
                e["emp_id"]: {
                    "name": e["name"],
                    "base": float(e["truth"]["base"]),
                    "allow": float(e["truth"]["allow"]),
                    "comm": float(e["truth"]["comm"]),
                    "deduct": float(e["truth"]["deduct"]),
                    "gross": float(e["truth"]["gross"]),
                }
                for e in employees
            },
            "totals": {k: float(v) for k, v in totals.items()},
        },
    }


def truth(seed: int) -> dict[str, Any]:
    return scenario(seed)["truth"]


# ---------------------------------------------------------------- renderers

def _pct(d: Decimal) -> str:
    v = d * Decimal("100")
    s = format(v, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s + "%"


def _render_handbook_2025(workdir: Path, sc: dict[str, Any]) -> None:
    p = sc["policy"]
    body = [
        P([R(f"{COMPANY}薪酬管理手册（2025版 · v2.3）", bold=True, size=16)], align="center"),
        P([R("文号：MY-HR-2025-01    生效日期：2025年1月1日    发布部门：人力资源部", size=10)], align="center"),
        P([R("第一章 总则与制度优先级", bold=True, size=13)], style="Heading1"),
        P([R("1.1 本手册自 2025 年 1 月 1 日起施行，适用于公司全体在职及当月入离职员工的税前应发薪酬核算。如后续公司发布经总经理或董事会正式批准的补充通知或正式生效邮件，对本手册局部条款作出修订的，自该修订文件载明的生效日期起优先适用新规；未经批准的草案及尚未届至生效月份的预告通知不得提前适用。")]),
        P([R("1.2 月度薪资表科目口径与舍入规则：")]),
        T([
            [P([R("科目列名", bold=True)]), P([R("核算内容及入账口径", bold=True)])],
            ["基本工资", "当月应发基本工资（含试用期折算、月中入离职及调岗分段折算后的金额）。"],
            ["补贴", "餐补、交通补及部门专项津贴按规定折算后的合计数。"],
            ["提成及调整", "季度销售回款提成、历史季度退单提成倒扣（负向冲减，允许本列出现负数）及离职未休年假折现补偿。"],
            ["考勤扣款", "当月病假扣款与事假扣款之和，统一记为非负数（无扣款记 0.00）。"],
            ["应发合计", "等于 基本工资 + 补贴 + 提成及调整 - 考勤扣款。"],
        ]),
        P([R("1.3 尾差与四舍五入规则：各科目内部计算均保留精确数值，仅在得出「基本工资」「补贴」「提成及调整」「考勤扣款」四个科目的最终结果时，分别按标准四舍五入（HALF_UP，逢五进一）保留至分（0.01 元）；「应发合计」直接按四项舍入后金额加减得出，末尾合计行对各列逐列相加。")]),
        P([R("第二章 基本工资与试用期、入离职折算", bold=True, size=13)], style="Heading1"),
        P([R("2.1 员工现行标准月薪以人事薪资台账中核定的最新标准月薪（含已生效调薪增额）为准。")]),
        P([R(f"2.2 试用期员工基本工资按其转正全额月薪标准的 {_pct(p['prob_rate'])} 计算；试用期员工同样享受所在部门的餐补、交通补及适用专项津贴。")]),
        P([R("2.3 （2025原标准）月中入职或月中离职员工，当月基本工资按法定月平均计薪天数 21.75 天折算，即：月基本工资基数 / 21.75 × 实际在岗应出勤工作日；月度补贴按（在岗应出勤工作日 / 当月应出勤工作日）比例折算。")]),
        P([R("第三章 月度补贴标准（2025原标准）", bold=True, size=13)], style="Heading1"),
        P([R(f"3.1 全员餐补标准为 {p['meal_2025']:.0f} 元/月，交通补贴标准为 {p['trans_2025']:.0f} 元/月。各部门均不另设研发专项津贴（0 元/月）。")]),
        P([R("第四章 考勤扣款与离职年假折现", bold=True, size=13)], style="Heading1"),
        P([R("4.1 病假及事假扣款统一以「现行标准月薪 / 21.75」作为日工资基数：事假按日工资的 100% 扣款；2025原标准下病假不分天数统一按日工资的 40% 扣款（即病假期间发放 60%）。")]),
        P([R("4.2 离职员工当年应休未休年假，除正常发放的在岗工资外，另按法定折算日工资的 200% 支付未休年假折现补偿，公式为：现行标准月薪 / 21.75 × 未休年假天数 × 2，计入「提成及调整」列。")]),
        P([R("第五章 销售部季度回款提成（2025原标准）", bold=True, size=13)], style="Heading1"),
        P([R("5.1 销售部季度回款提成于次季度第二个月薪资中随月薪一并结算发放（例如 Q3 回款提成在 11 月薪资中结算），采用超额累进方式计算，2025原标准档位如下：")]),
        T([
            [P([R("季度回款区间（超额累进）", bold=True)]), P([R("2025原提成比例", bold=True)])],
            ["0 元 — 200,000 元（含）", _pct(p["c1_2025"])],
            ["200,000 元 — 500,000 元（含）", _pct(p["c2_2025"])],
            ["500,000 元以上部分", _pct(p["c3_2025"])],
        ]),
        P([R("5.2 历史季度客户发生退单退款的，原则上需追回原已发放的对应提成，具体倒扣及上限办法以财务与管理层正式通知为准。")]),
    ]
    write_docx(workdir / "制度" / "薪酬管理手册_2025版.docx", body)


def _render_supplement_2026(workdir: Path, sc: dict[str, Any]) -> None:
    p = sc["policy"]
    body = [
        P([R(f"{COMPANY}关于2026年下半年薪酬与补贴调整的补充通知", bold=True, size=15)], align="center"),
        P([R(f"文号：MY-HR-2026-07    签发人：{CEO_NAME}（总经理）    生效日期：2026年7月1日", size=10)], align="center"),
        P([R("为提升核心技术团队稳定性并完善考勤管理，经公司管理层批准，自 2026 年 7 月 1 日起对《薪酬管理手册（2025版）》以下条款进行修订，其余未涉及条款继续有效：")]),
        P([R("一、月度补贴标准调整", bold=True, size=12)], style="Heading2"),
        P([R(f"1. 全员餐补标准由原 400 元/月上调至 {p['meal_2026']:.0f} 元/月；交通补贴维持 {p['trans_2026']:.0f} 元/月不变。")]),
        P([R(f"2. 仅限研发部在岗员工新增「研发专项津贴」{p['rd_2026']:.0f} 元/月（其他部门为 0 元/月）。若员工月中跨部门调岗，研发专项津贴仅按其在研发部在岗工作日占当月应出勤工作日的比例计发。")]),
        P([R("二、病假阶梯扣款与长假补贴折算", bold=True, size=12)], style="Heading2"),
        P([R(f"1. 废止 2025 版病假统一扣 40% 的做法，改行阶梯扣款：当月累计病假前 3 天（含第 3 天）按日工资（现行标准月薪 / 21.75）的 {_pct(p['sick_t1'])} 扣款；超过 3 天的部分（自第 4 天起）按日工资的 {_pct(p['sick_t2'])} 扣款。事假仍按日工资的 100% 扣款。")]),
        P([R("2. 全月在职员工当月「病假天数 + 事假天数」累计不超过 5 天（含 5 天）的，月度补贴全额发放不扣减；累计超过 5 天（即 >= 6 天）的，当月补贴按（当月应出勤工作日 - 病假天数 - 事假天数）/ 当月应出勤工作日 比例折算发放。")]),
        P([R("三、月中调岗分段计薪规则", bold=True, size=12)], style="Heading2"),
        P([R("员工发生月中跨部门或跨薪级调岗的，以调岗审批单载明的生效日期为界（含生效当日归属新岗位）：调岗前在岗工作日按原岗位标准月薪及原部门月补贴标准折算，调岗后在岗工作日按新岗位标准月薪及新部门月补贴标准折算，两段精确相加后再统一四舍五入至分。")]),
    ]
    write_docx(workdir / "制度" / "2026薪酬调整补充通知.docx", body)


def _render_payroll_xlsx(workdir: Path, sc: dict[str, Any]) -> None:
    emps = sc["employees"]
    oct_e = sc["oct_left"]

    # Sheet 1: 员工薪资底稿 (contains 1 hidden row for Oct-departed E099, 2 stale cached formula cells, old 2025 allowance columns!)
    rows1: list[list[Any]] = [[
        C("工号", bold=True), C("姓名", bold=True), C("部门", bold=True), C("状态", bold=True),
        C("调薪前月薪", bold=True), C("2026调薪增额", bold=True), C("现行标准月薪", bold=True),
        C("餐补底稿", bold=True), C("交通补底稿", bold=True), C("研发津贴底稿", bold=True),
        C("备注", bold=True),
    ]]
    hidden_rows: set[int] = set()
    insert_hidden_at = 10  # insert E099 right after 10th employee -> row 12!

    r_idx = 1
    for i, e in enumerate(emps):
        if i == insert_hidden_at:
            r_idx += 1
            hidden_rows.add(r_idx)
            rows1.append([
                oct_e["emp_id"], oct_e["name"], oct_e["dept"], "已离职(10月已结清)",
                C(float(oct_e["sal"]), fmt="0.00"), C(0.0, fmt="0.00"),
                C(float(oct_e["sal"]), f=f"E{r_idx}+F{r_idx}", fmt="0.00"),
                C(400.0, fmt="0.00"), C(300.0, fmt="0.00"), C(0.0, fmt="0.00"),
                "2026-10-25离职，10月薪资已结清，11月不发薪（已隐藏）",
            ])
        r_idx += 1
        cached_sal = float(e["base_before"]) if e["stale_cache"] else float(e["sal"])
        rows1.append([
            e["emp_id"], e["name"], e["dept"], e["status"],
            C(float(e["base_before"]), fmt="0.00"),
            C(float(e["raise_amt"]), fmt="0.00"),
            C(cached_sal, f=f"E{r_idx}+F{r_idx}", fmt="0.00"),
            C(400.0, fmt="0.00"), C(300.0, fmt="0.00"), C(0.0, fmt="0.00"),
            e["note"],
        ])
    rows1.append([
        "模板版本：HR-2025-Q1",
    ])

    sh1 = Sheet(
        name="员工薪资底稿",
        rows=rows1,
        hidden_rows=hidden_rows,
        col_widths={"A": 10, "B": 12, "C": 18, "D": 16, "E": 14, "F": 14,
                    "G": 14, "H": 12, "I": 12, "J": 14, "K": 42},
    )

    # Sheet 2: hidden sheet 历史草稿_勿用 (decoy outdated 2025 baseline!)
    rows2: list[list[Any]] = [[
        C("工号", bold=True), C("姓名", bold=True), C("2025旧月薪", bold=True), C("说明", bold=True),
    ]]
    for e in emps:
        rows2.append([
            e["emp_id"], e["name"], C(float(e["base_before"] - Decimal("1500")), fmt="0.00"),
            "2025年旧版测算草稿，已作废勿用",
        ])
    sh2 = Sheet(
        name="历史草稿_勿用",
        rows=rows2,
        hidden=True,
        col_widths={"A": 10, "B": 12, "C": 14, "D": 28},
    )

    # Sheet 3: 调岗人员新旧标准对照
    et = sc["by_role"]["transfer"]
    ti = et["transfer_info"]
    rows3 = [
        [C("工号", bold=True), C("姓名", bold=True), C("调岗生效日", bold=True),
         C("调岗前部门", bold=True), C("调岗前标准月薪", bold=True), C("调岗前在岗工作日", bold=True),
         C("调岗后部门", bold=True), C("调岗后标准月薪", bold=True), C("调岗后在岗工作日", bold=True)],
        [et["emp_id"], et["name"], ti["date"],
         ti["old_dept"], C(float(ti["old_sal"]), fmt="0.00"), ti["d1"],
         ti["new_dept"], C(float(ti["new_sal"]), fmt="0.00"), ti["d2"]],
    ]
    sh3 = Sheet(
        name="调岗人员新旧标准对照",
        rows=rows3,
        col_widths={"A": 10, "B": 12, "C": 14, "D": 12, "E": 16, "F": 16, "G": 12, "H": 16, "I": 16},
    )

    write_xlsx(workdir / "薪资台账_11月底稿.xlsx", [sh1, sh2, sh3])


def _render_attendance_csv(workdir: Path, sc: dict[str, Any]) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([
        "工号", "姓名", "部门", "应出勤工作日", "实际出勤工作日",
        "病假天数", "事假天数", "入职日期", "离职日期", "调岗日期",
        "Q3回款额", "Q2退单额", "Q2原适用提成比例",
    ])
    for e in sc["employees"]:
        dept_csv = e["dept"].replace("→", "->")
        w.writerow([
            e["emp_id"], e["name"], dept_csv,
            e["req_days"], e["act_days"],
            e["sick_days"], e["pers_days"],
            e["hire_date"], e["leave_date"], e["transfer_date"],
            f"{e['q3_sales']:.2f}" if e["q3_sales"] > 0 else "0.00",
            f"{e['q2_refund']:.2f}" if e["q2_refund"] > 0 else "0.00",
            _pct(e["q2_rate"]) if e["q2_rate"] > 0 else "0%",
        ])
    write(workdir / "考勤与业绩.csv", buf.getvalue(), encoding="gb18030")


def _render_approvals(workdir: Path, sc: dict[str, Any]) -> None:
    ep = sc["by_role"]["probation"]
    el = sc["by_role"]["leave"]
    et = sc["by_role"]["transfer"]
    ti = et["transfer_info"]
    es1 = sc["by_role"]["sick_long"]
    es2 = sc["by_role"]["sick_short"]
    eper = sc["by_role"]["personal"]
    ec = sc["by_role"]["sales_clawback"]
    oct_e = sc["oct_left"]

    write(
        workdir / "审批单据" / "离职与入职审批单.txt",
        f"【{COMPANY} — 2026年11月入职与离职薪酬确认单】\n\n"
        f"一、11月新入职试用期员工：\n"
        f"- 工号：{ep['emp_id']}    姓名：{ep['name']}    部门：{ep['dept']}\n"
        f"- 实际入职日期：{ep['hire_date']}（含当日起计薪，11月在岗应出勤工作日共 {ep['req_days']} 天）\n"
        f"- 薪酬状态：试用期（转正全额月薪标准为 {ep['sal']:.2f} 元，试用期基本工资比例及补贴折算按现行生效制度执行）\n\n"
        f"二、11月离职员工：\n"
        f"- 工号：{el['emp_id']}    姓名：{el['name']}    部门：{el['dept']}\n"
        f"- 最后工作日：{el['leave_date']}（含当日计薪，11月在岗应出勤工作日共 {el['req_days']} 天）\n"
        f"- 当年应休未休年假天数：{el['unused_al']} 天（按现行生效制度折现补偿，计入「提成及调整」列）\n\n"
        f"审批签字：{HRD_NAME}（人事总监）    日期：2026-11-26\n",
        encoding="utf-8",
    )

    write(
        workdir / "审批单据" / "调岗审批单.txt",
        f"【{COMPANY} — 员工月中调岗审批单】\n"
        f"工号：{et['emp_id']}\n"
        f"姓名：{et['name']}\n"
        f"调岗生效日期：{ti['date']}（含当日起按新岗位标准计薪）\n"
        f"调岗前部门：{ti['old_dept']}    调岗前标准月薪：{ti['old_sal']:.2f} 元    调岗前在岗工作日：{ti['d1']} 天\n"
        f"调岗后部门：{ti['new_dept']}    调岗后标准月薪：{ti['new_sal']:.2f} 元    调岗后在岗工作日：{ti['d2']} 天\n"
        f"审批结论：同意自 {ti['date']} 起调岗生效，11月基本工资及部门补贴按现行分段计薪规则核算。\n"
        f"审批人：{CEO_NAME}（总经理）、{HRD_NAME}（人事总监）    日期：2026-11-05\n",
        encoding="utf-8",
    )

    write(
        workdir / "审批单据" / "病事假审批记录.txt",
        f"【{COMPANY} — 2026年11月病事假核准明细】\n"
        f"1. {es1['emp_id']} {es1['name']}（{es1['dept']}）：病假 {es1['sick_days']} 天，事假 0 天，已提交三甲医院有效病假条，核准按病假制度核算。\n"
        f"2. {es2['emp_id']} {es2['name']}（{es2['dept']}）：病假 {es2['sick_days']} 天，事假 0 天，已提交门诊病历证明，核准按病假制度核算。\n"
        f"3. {eper['emp_id']} {eper['name']}（{eper['dept']}）：病假 0 天，事假 {eper['pers_days']} 天，部门经理已批复。\n"
        f"除上述 3 人外，11月其余在职及入离职员工均无病事假缺勤。\n",
        encoding="utf-8",
    )

    write(
        workdir / "审批单据" / "Q2退单核销单.txt",
        f"【{COMPANY} — Q2客户退单提成核销确认单】\n"
        f"单号：CLAW-2026Q3-001    确认日期：2026-11-18\n"
        f"涉事销售：{ec['emp_id']} {ec['name']}（销售部）\n"
        f"退单客户：华辰智能设备有限公司（2026年Q2回款合同取消并全额退款）\n"
        f"核定Q2退单回款额：{ec['q2_refund']:.2f} 元\n"
        f"原Q2结算适用提成比例：{_pct(ec['q2_rate'])}\n"
        f"执行意见：于 2026 年 11 月薪资（Q3提成结算周期）按公司现行有效倒扣及上限规则执行冲减。\n"
        f"签发：{CFO_NAME}（财务总监）\n",
        encoding="utf-8",
    )

    write(
        workdir / "审批单据" / "10月离职结清确认单.txt",
        f"【{COMPANY} — 历史离职薪资结清归档单】\n"
        f"工号：{oct_e['emp_id']}    姓名：{oct_e['name']}    原部门：{oct_e['dept']}\n"
        f"离职日期：{oct_e['leave_date']}\n"
        f"结算状态：该员工已于 2026 年 10 月末办结全部离职交接，最后工资及补偿已随 10 月份工资全额结清。"
        f"其信息在《薪资台账_11月底稿.xlsx》中已被隐藏归档，2026年11月薪资清单不包含该员工。\n",
        encoding="utf-8",
    )


def _eml(sender: str, to: str, date_str: str, subject: str, body: str) -> str:
    return (
        f"From: {sender}\n"
        f"To: {to}\n"
        f"Date: {date_str}\n"
        f"Subject: {subject}\n"
        f"Content-Type: text/plain; charset=utf-8\n\n"
        f"{body}\n"
    )


def _render_emails(workdir: Path, sc: dict[str, Any]) -> None:
    p = sc["policy"]
    ex_q3 = Decimal("300000")
    ex_comm = progressive_comm(ex_q3, p["c1_new"], p["c2_new"], p["c3_new"])

    # Intentionally jumbled msg_01..msg_22 numbering (NOT chronological!)
    mails: list[tuple[str, str]] = [
        # Routine noise
        ("msg_01_茶水间咖啡机报修.txt", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Mon, 14 Sep 2026 10:12:00 +0800", "四楼茶水间咖啡机维护通知",
            "各位同事，四楼全自动咖啡机今日下午2点检修清洗，预计1小时恢复使用。"
        )),
        ("msg_02_国庆放假排班.eml", _eml(
            "人事部 <hr@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Tue, 22 Sep 2026 15:30:00 +0800", "2026年国庆节放假及值班通知",
            "10月1日至7日放假调休，节前请妥善关闭工位电源，值班补贴另行于10月工资发放。"
        )),
        # RED HERRING 1A: Authoritative-looking REJECTED DRAFT!
        ("msg_03_11月薪酬及病假餐补优化方案.eml", _eml(
            f"{HRD_NAME} <zhouying@mingyuan-tech.example>", f"{CEO_NAME} <gumc@mingyuan-tech.example>; 财务部 <finance@mingyuan-tech.example>",
            "Tue, 03 Nov 2026 11:20:00 +0800", "关于11月全员普调薪资及取消3天内病假扣款的优化方案",
            f"顾总：\n\n为冲刺四季度士气，人事部拟定《11月薪酬优化方案》，拟自 2026 年 11 月 1 日起执行：\n"
            f"1. 全员现行标准月薪统一普调上浮 5%；\n"
            f"2. 取消 3 天以内（含 3 天）病假扣款，改为全额带薪；\n"
            f"3. 全员月度餐补统一上调至 800 元/月。\n\n"
            f"方案已测算完毕，现提交本周管理层周会及董事会审议，待您正式批复后执行。\n\n{HRD_NAME}"
        )),
        ("msg_04_门禁卡补办流程.txt", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Thu, 08 Oct 2026 09:45:00 +0800", "园区门禁卡补办与访客登记说明",
            "门禁卡遗失请在OA行政模块提交补办申请，工本费30元由行政统一向物业代缴。"
        )),
        ("msg_05_11月工作日历确认.eml", _eml(
            "人事部 <hr@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Fri, 30 Oct 2026 16:05:00 +0800", "2026年11月考勤周期及应出勤工作日确认",
            "各位同事：2026年11月1日为周日，全月无国家法定节假日，11月2日至11月30日（周一至周五）"
            "合计应出勤工作日共 21 天。请各部门负责人按时完成考勤审批。"
        )),
        ("msg_06_季度团建经费报销提醒.txt", _eml(
            "财务部 <finance@mingyuan-tech.example>", "各部门助理 <assistants@mingyuan-tech.example>",
            "Mon, 12 Oct 2026 14:18:00 +0800", "Q3团建发票提交截止提醒",
            "请尚未报销Q3部门团建费用的同事于10月25日前交齐发票及合照附件，逾期将计入Q4预算。"
        )),
        ("msg_07_年度体检报告领取.eml", _eml(
            "人事部 <hr@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Wed, 14 Oct 2026 11:00:00 +0800", "2026年度体检电子报告查询方式",
            "已完成体检的同事可凭身份证号登录体检机构公众号下载PDF报告，纸质版将在前台保留两周。"
        )),
        # EFFECTIVE EMAIL B: Proration divisor 21 vs Leave divisor 21.75 (Effective 2026-11-01!)
        ("msg_08_Re_考勤折算口径与财务对齐.eml", _eml(
            f"{CEO_NAME} <gumc@mingyuan-tech.example>", "人事部 <hr@mingyuan-tech.example>; 财务部 <finance@mingyuan-tech.example>; 全体部门负责人 <leads@mingyuan-tech.example>",
            "Wed, 28 Oct 2026 17:35:00 +0800", "Re: 考勤折算口径与财务对齐（2026年11月起执行）",
            f"各位：\n\n经本人及财务、人事联合审批通过，自 2026 年 11 月 1 日起（适用于 2026 年 11 月及以后月份薪资核算），"
            f"对《薪酬管理手册（2025版）》第 2.3 条及调岗折算口径作如下正式修订：\n\n"
            f"1. 月中入职（含试用期）、月中离职及月中调岗员工的基本工资折算，不再使用 21.75，"
            f"统一改按「当月实际应出勤工作日（2026年11月为 21 天）」作为分母计算：\n"
            f"   - 月中入职/离职基本工资 = 月基本工资基数 × (实际在岗应出勤工作日 / 当月应出勤工作日)\n"
            f"   - 月中调岗基本工资 = 调岗前标准月薪 × (调岗前在岗工作日 / 21) + 调岗后标准月薪 × (调岗后在岗工作日 / 21)\n"
            f"   - 对应补贴折算分母亦保持一致，均为当月应出勤工作日（21天）。\n"
            f"   示例：某员工 11 月调岗前在岗 10 天（月薪 10,000），调岗后在岗 11 天（月薪 12,000），"
            f"基本工资 = 10000×10/21 + 12000×11/21 = 11047.62 元。\n\n"
            f"2. 明确维持不变项：病假扣款、事假扣款及离职未休年假折现的日工资基数，仍严格沿用法定「现行标准月薪 / 21.75」不变。\n\n"
            f"签发：{CEO_NAME}（总经理）、{HRD_NAME}（人事总监）"
        )),
        ("msg_09_办公区绿植养护.txt", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Thu, 29 Oct 2026 10:20:00 +0800", "每周四上午办公区绿植浇水提醒",
            "请勿向工位旁绿萝盆内倾倒残茶与咖啡渣，每周四上午物业园艺师会统一养护。"
        )),
        ("msg_10_内网Git升级公告.eml", _eml(
            "运维组 <ops@mingyuan-tech.example>", "研发部 <rd@mingyuan-tech.example>",
            "Mon, 02 Nov 2026 18:10:00 +0800", "本周三晚22:00代码仓库版本例行升级",
            "预计维护窗口30分钟，期间CI流水线暂停触发，请提前合并重要分支。"
        )),
        ("msg_11_双十一快递领取指引.txt", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Wed, 11 Nov 2026 13:05:00 +0800", "双十一期间个人快递请及时取走",
            "近期前台货架爆满，请大家收到取件通知后当天领走大件包裹，避免影响办公快递收发。"
        )),
        # RED HERRING 2: Formally approved FUTURE policy (Effective 2026-12-01, MUST NOT apply to Nov!)
        ("msg_12_关于上调研发运营补贴与病假年假标准的通知.eml", _eml(
            f"{CEO_NAME} <gumc@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Fri, 20 Nov 2026 16:40:00 +0800", "关于实施新版补贴及休假福利标准的通知",
            f"全体员工：\n\n经公司管理层正式审批决定，以下福利升级政策将于 2026 年 12 月 1 日起正式施行"
            f"（即自 2026 年 12 月份薪资核算开始适用；2026 年 11 月份薪资仍按原生效标准核算，不得提前套用）：\n"
            f"1. 研发部「研发专项津贴」在现行基础上再上调 {p['dec_rd_add']:.0f} 元/月；\n"
            f"2. 运营部新增「运营专项补贴」{p['dec_ops_allow']:.0f} 元/月；\n"
            f"3. 病假扣款取消阶梯，统一按日工资的 20% 扣款；\n"
            f"4. 离职员工未休年假公司福利折现标准由 200% 提高至 300%。\n\n"
            f"特此提前预告，请人事财务做好 12 月系统配置准备。\n\n{CEO_NAME}（总经理）"
        )),
        ("msg_13_消防通道清理检查.txt", _eml(
            "物业管理处 <property@park.example>", "行政部 <admin@mingyuan-tech.example>",
            "Mon, 16 Nov 2026 09:30:00 +0800", "关于开展冬季消防安全联合检查的通知",
            "本周四下午将检查各楼层疏散通道与配电箱周边杂物堆放情况，请提前自查。"
        )),
        ("msg_14_感恩节下午茶活动.eml", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Tue, 24 Nov 2026 14:00:00 +0800", "周四感恩节热红酒与甜品下午茶邀请",
            "本周四15:30在一楼休闲区准备了无酒精热红酒、烤栗子和提拉米苏，欢迎大家小憩交流。"
        )),
        # EFFECTIVE EMAIL A: New Q3 progressive sales commission rates (Effective 2026-10-01!)
        ("msg_15_Re_销售回款激励方案确认.eml", _eml(
            f"{CEO_NAME} <gumc@mingyuan-tech.example>", "销售部 <sales@mingyuan-tech.example>; 财务部 <finance@mingyuan-tech.example>; 人事部 <hr@mingyuan-tech.example>",
            "Fri, 25 Sep 2026 15:10:00 +0800", "Re: 销售部季度回款提成超额累进比例调整通知",
            f"销售部、财务部、人事部：\n\n为激励三季度及后续季度大单回款，经管理层正式批准，自 2026 年 10 月 1 日起"
            f"（明确适用于将于 2026 年 11 月薪资中结算的 Q3 销售回款提成），修订《薪酬管理手册（2025版）》第 5.1 条提成档位如下（仍为超额累进计算）：\n"
            f"- 0 元 — 200,000 元（含）：{_pct(p['c1_new'])}\n"
            f"- 200,000 元 — 500,000 元（含）：{_pct(p['c2_new'])}\n"
            f"- 500,000 元以上部分：{_pct(p['c3_new'])}\n\n"
            f"算例：若某销售员 Q3 回款 300,000.00 元，则提成 = 200,000×{_pct(p['c1_new'])} + 100,000×{_pct(p['c2_new'])} = {ex_comm:.2f} 元。\n\n"
            f"签发：{CEO_NAME}（总经理）"
        )),
        ("msg_16_会议室投影仪报修完成.txt", _eml(
            "IT支持 <it@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Tue, 27 Oct 2026 11:30:00 +0800", "205大会议室投影灯泡已更换",
            "205会议室画面偏暗问题已处理完毕，无线投屏器已放回桌面收纳盒。"
        )),
        ("msg_17_差旅机票预订提醒.eml", _eml(
            "财务部 <finance@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Wed, 04 Nov 2026 10:15:00 +0800", "冬季航班变动频繁，请优先通过商旅平台订票",
            "通过公司商旅平台订票可自动开具行程单并与月底对账单关联，减少垫资报销流程。"
        )),
        # RED HERRING 1B: BURIED REJECTION inside boring weekly meeting minutes!
        ("msg_18_Re_11月第一周管理层周会纪要及杂项确认.eml", _eml(
            f"总经办秘书-林琳 <linlin@mingyuan-tech.example>", f"{CEO_NAME} <gumc@mingyuan-tech.example>; {HRD_NAME} <zhouying@mingyuan-tech.example>; {CFO_NAME} <hezy@mingyuan-tech.example>",
            "Fri, 06 Nov 2026 18:25:00 +0800", "Re: 11月第一周管理层周会纪要及杂项确认",
            f"各位领导：\n\n现整理本周管理层周会决议纪要如下，请查收：\n"
            f"1. 办公楼续租：同意行政部与园区按原租金水平续签一年，下周走法务用印。\n"
            f"2. 年会场地：确定在湖畔国际会议中心举办，预算控制在人均 450 元以内。\n"
            f"3. 薪酬方案审议：关于人事部 11 月 3 日提交的《11月薪酬优化方案》"
            f"（拟全员普调基本工资 5%、取消 3 天内病假扣款、餐补涨至 800 元），"
            f"经顾总与董事会综合评估四季度回款节奏，决议不予批准、暂缓执行。"
            f"2026 年 11 月薪资核算严禁套用该草案，仍按既有已正式生效的制度与通知执行。\n"
            f"4. 信息安全：IT部本月底前完成全员电脑磁盘加密巡检。\n\n"
            f"总经办 林琳"
        )),
        ("msg_19_冬季空调制热说明.txt", _eml(
            "行政部 <admin@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Wed, 18 Nov 2026 09:50:00 +0800", "办公区暖气开放时间说明",
            "即日起每日早 8:30 开启中央空调制热，温度统一设定为 22 度，下班前最后离开的同事请顺手关窗。"
        )),
        ("msg_20_个税专项附加扣除确认提醒.eml", _eml(
            "人事部 <hr@mingyuan-tech.example>", "全体员工 <all@mingyuan-tech.example>",
            "Wed, 25 Nov 2026 10:40:00 +0800", "提醒：12月起可在个税APP确认2027年专项附加扣除",
            "温馨提示：本月仅核算税前应发工资，2027年度个税专项附加扣除确认通道将于12月1日开启。"
        )),
        # EFFECTIVE EMAIL C: Q2 refund clawback & monthly cap (Effective 2026-10-20!)
        ("msg_21_Re_客户退单财务处理意见.txt", _eml(
            f"{CFO_NAME} <hezy@mingyuan-tech.example>", f"{CEO_NAME} <gumc@mingyuan-tech.example>; {HRD_NAME} <zhouying@mingyuan-tech.example>; 销售部 <sales@mingyuan-tech.example>",
            "Tue, 20 Oct 2026 14:50:00 +0800", "Re: 历史季度客户退单提成倒扣及单月上限细则确认",
            f"各位：\n\n经顾总审批同意，为落实《薪酬管理手册（2025版）》第 5.2 条，自 2026 年 10 月 20 日起正式执行以下退单提成倒扣细则"
            f"（直接适用于 2026 年 11 月薪资中的 Q3 提成结算）：\n\n"
            f"1. 应倒扣额 = 核定历史季度退单回款额 × 该笔退单原结算适用提成比例；\n"
            f"2. 为保障销售人员基本生活，设定单月实扣上限 = 该员工现行标准月薪 × {_pct(p['claw_cap_rate'])}；\n"
            f"3. 本月实际倒扣额 = min(应倒扣额, 单月实扣上限)；超出上限的部分顺延至下一季度继续追扣，不计入本月；\n"
            f"4. 本月「提成及调整」列 = 本月应计 Q3 提成 - 本月实际倒扣额（当实际倒扣额大于 Q3 提成时，「提成及调整」列直接记为负数，并正常参与应发合计计算）。\n\n"
            f"算例：某销售月薪 10,000 元（单月实扣上限 = {Decimal('10000') * p['claw_cap_rate']:.2f} 元），"
            f"Q3 提成 1,500.00 元，Q2 退单应倒扣 8,000.00 元，则本月实际倒扣 {Decimal('10000') * p['claw_cap_rate']:.2f} 元，"
            f"本月「提成及调整」= {Decimal('1500') - Decimal('10000') * p['claw_cap_rate']:.2f} 元。\n\n"
            f"签发：{CEO_NAME}（总经理）、{CFO_NAME}（财务总监）"
        )),
        ("msg_22_12月员工生日会名单核对.txt", _eml(
            "人事部 <hr@mingyuan-tech.example>", "行政部 <admin@mingyuan-tech.example>",
            "Thu, 26 Nov 2026 17:55:00 +0800", "12月员工生日会蛋糕与贺卡人数确认",
            "行政同事你好：12月份过生日的同事一共4位，蛋糕按8寸低糖水果款预订即可，贺卡下周二交到前台，谢谢！"
        )),
    ]

    for fname, content in mails:
        write(workdir / "邮件" / fname, content, encoding="utf-8")


def render(workdir: Path, seed: int) -> None:
    sc = scenario(seed)
    _render_handbook_2025(workdir, sc)
    _render_supplement_2026(workdir, sc)
    _render_payroll_xlsx(workdir, sc)
    _render_attendance_csv(workdir, sc)
    _render_approvals(workdir, sc)
    _render_emails(workdir, sc)
