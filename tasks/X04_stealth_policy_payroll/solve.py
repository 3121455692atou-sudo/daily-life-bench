"""Independent reference solution for X04_stealth_policy_payroll.

Reads ONLY files inside workdir (never imports gen.py).
"""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from lib.common import norm_text, read_text_any
from lib.docx import read_docx
from lib.xlsx import read_xlsx

D0 = Decimal("0.00")
DIV_2175 = Decimal("21.75")
WORKDAYS_NOV = Decimal("21")


def _q2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(v: Any) -> Decimal:
    s = norm_text(str(v or "")).replace(",", "").replace("元", "").replace("%", "").strip()
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    return Decimal(m.group(0)) if m else D0


def _pct_dec(s: str) -> Decimal:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", norm_text(s))
    return Decimal(m.group(1)) / Decimal("100") if m else D0


def _progressive(amt: Decimal, r1: Decimal, r2: Decimal, r3: Decimal) -> Decimal:
    t1 = Decimal("200000")
    t2 = Decimal("500000")
    if amt <= 0:
        return D0
    b1 = min(amt, t1)
    b2 = min(max(amt - t1, D0), t2 - t1)
    b3 = max(amt - t2, D0)
    return b1 * r1 + b2 * r2 + b3 * r3


def _parse_policies(
    workdir: Path,
    *,
    only_2025: bool = False,
    apply_rejected_draft: bool = False,
    apply_dec_future: bool = False,
) -> dict[str, Any]:
    # 1. Baseline 2025 handbook
    h25 = read_docx(workdir / "制度" / "薪酬管理手册_2025版.docx").all_text()
    pol: dict[str, Any] = {
        "meal": Decimal("400"),
        "trans": Decimal("300"),
        "rd": D0,
        "ops": D0,
        "prob_rate": Decimal("0.80"),
        "prorate_div": DIV_2175,
        "leave_div": DIV_2175,
        "sick_flat": Decimal("0.40"),
        "sick_tiered": False,
        "sick_t1": Decimal("0.40"),
        "sick_t2": Decimal("0.40"),
        "sick_waive_3": False,
        "allow_abs_thresh": 999,
        "c1": Decimal("0.020"),
        "c2": Decimal("0.035"),
        "c3": Decimal("0.050"),
        "claw_cap_rate": None,
        "al_mult": Decimal("2"),
        "salary_raise_mult": Decimal("1"),
    }
    m = re.search(r"全员餐补标准为\s*(\d+)\s*元", h25)
    if m:
        pol["meal"] = Decimal(m.group(1))
    m = re.search(r"交通补贴标准为\s*(\d+)\s*元", h25)
    if m:
        pol["trans"] = Decimal(m.group(1))
    m = re.search(r"转正全额月薪标准的\s*(\d+(?:\.\d+)?)%", h25)
    if m:
        pol["prob_rate"] = Decimal(m.group(1)) / Decimal("100")

    if only_2025:
        return pol

    # 2. July 2026 Supplement (effective 2026-07-01 <= 2026-11)
    s26 = read_docx(workdir / "制度" / "2026薪酬调整补充通知.docx").all_text()
    m = re.search(r"餐补标准由原\s*\d+\s*元/月上调至\s*(\d+)\s*元", s26)
    if m:
        pol["meal"] = Decimal(m.group(1))
    m = re.search(r"研发专项津贴[」”\"]?\s*(\d+)\s*元", s26)
    if m:
        pol["rd"] = Decimal(m.group(1))
    m = re.search(r"前\s*3\s*天.*?(\d+(?:\.\d+)?)%\s*扣款.*?超过\s*3\s*天.*?(\d+(?:\.\d+)?)%\s*扣款", s26)
    if m:
        pol["sick_tiered"] = True
        pol["sick_t1"] = Decimal(m.group(1)) / Decimal("100")
        pol["sick_t2"] = Decimal(m.group(2)) / Decimal("100")
    if "累计超过 5 天" in s26 or "超过5天" in s26:
        pol["allow_abs_thresh"] = 5

    # 3. Scan all emails in 邮件/ to determine rejected drafts & effective dates
    mails = []
    for p in sorted((workdir / "邮件").iterdir()):
        if p.is_file():
            mails.append((p.name, read_text_any(p)))

    draft_rejected = any(
        ("不予批准" in txt or "暂缓执行" in txt) and "11月薪酬优化方案" in txt
        for _, txt in mails
    )

    for _, txt in mails:
        # Check if this is the rejected Nov draft
        if "拟自 2026 年 11 月 1 日起执行" in txt and "普调上浮 5%" in txt:
            if apply_rejected_draft or not draft_rejected:
                pol["salary_raise_mult"] = Decimal("1.05")
                pol["sick_waive_3"] = True
                pol["meal"] = Decimal("800")
            continue

        # Check if this is the December future-effective notice (effective 2026-12-01 > 2026-11!)
        if "2026 年 12 月 1 日起正式施行" in txt:
            if apply_dec_future:
                m_rd = re.search(r"研发专项津贴.*?再上调\s*(\d+)\s*元", txt)
                if m_rd:
                    pol["rd"] += Decimal(m_rd.group(1))
                m_ops = re.search(r"运营专项补贴[」”\"]?\s*(\d+)\s*元", txt)
                if m_ops:
                    pol["ops"] = Decimal(m_ops.group(1))
                if "统一按日工资的 20% 扣款" in txt:
                    pol["sick_tiered"] = False
                    pol["sick_flat"] = Decimal("0.20")
                if "提高至 300%" in txt:
                    pol["al_mult"] = Decimal("3")
            continue

        # Effective Email A: Sales commission tiers effective 2026-10-01
        if "2026 年 10 月 1 日起" in txt and "超额累进" in txt:
            m1 = re.search(r"0\s*元\s*[—\-]\s*200,000\s*元（含）[：:]\s*(\d+(?:\.\d+)?)%", txt)
            m2 = re.search(r"200,000\s*元\s*[—\-]\s*500,000\s*元（含）[：:]\s*(\d+(?:\.\d+)?)%", txt)
            m3 = re.search(r"500,000\s*元以上部分[：:]\s*(\d+(?:\.\d+)?)%", txt)
            if m1 and m2 and m3:
                pol["c1"] = Decimal(m1.group(1)) / Decimal("100")
                pol["c2"] = Decimal(m2.group(1)) / Decimal("100")
                pol["c3"] = Decimal(m3.group(1)) / Decimal("100")

        # Effective Email B: Mid-month proration divisor = 21 (effective 2026-11-01)
        if "2026 年 11 月 1 日起" in txt and "不再使用 21.75" in txt:
            pol["prorate_div"] = WORKDAYS_NOV

        # Effective Email C: Q2 refund clawback & monthly cap (effective 2026-10-20)
        if "2026 年 10 月 20 日起" in txt and "单月实扣上限" in txt:
            mc = re.search(r"现行标准月薪\s*[×xX*]\s*(\d+(?:\.\d+)?)%", txt)
            if mc:
                pol["claw_cap_rate"] = Decimal(mc.group(1)) / Decimal("100")

    return pol


def _parse_xlsx(workdir: Path, *, trust_cached_salary: bool = False) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    wb = read_xlsx(workdir / "薪资台账_11月底稿.xlsx")
    sh1 = wb["员工薪资底稿"]
    emps: dict[str, dict[str, Any]] = {}
    for r in range(2, sh1.max_row + 1):
        if r in sh1.hidden_rows:
            continue
        c_id = sh1.cells.get((r, 1))
        if not c_id or not isinstance(c_id.value, str) or not re.match(r"^E\d{3}$", c_id.value.strip()):
            continue
        emp_id = c_id.value.strip()
        name = str(sh1.cells[(r, 2)].value).strip()
        dept = str(sh1.cells[(r, 3)].value).strip()
        status = str(sh1.cells[(r, 4)].value).strip()
        base_before = _dec(sh1.cells[(r, 5)].value)
        raise_amt = _dec(sh1.cells[(r, 6)].value)
        c_sal = sh1.cells[(r, 7)]
        if trust_cached_salary:
            sal = _dec(c_sal.value)
        else:
            # Evaluate simple =E{r}+F{r} formula directly from source cells
            if c_sal.formula and re.fullmatch(r"E\d+\+F\d+", c_sal.formula.replace(" ", "")):
                sal = base_before + raise_amt
            else:
                sal = _dec(c_sal.value)
        emps[emp_id] = {
            "emp_id": emp_id,
            "name": name,
            "dept": dept,
            "status": status,
            "sal": sal,
        }

    sh3 = wb["调岗人员新旧标准对照"]
    transfers: dict[str, dict[str, Any]] = {}
    for row in sh3.rows(values_only=True)[1:]:
        if not row or not row[0]:
            continue
        eid = str(row[0]).strip()
        if not re.match(r"^E\d{3}$", eid):
            continue
        transfers[eid] = {
            "old_dept": str(row[3]).strip(),
            "old_sal": _dec(row[4]),
            "d1": int(row[5]),
            "new_dept": str(row[6]).strip(),
            "new_sal": _dec(row[7]),
            "d2": int(row[8]),
        }
    return emps, transfers


def _parse_attendance(workdir: Path) -> dict[str, dict[str, Any]]:
    txt = read_text_any(workdir / "考勤与业绩.csv")
    out: dict[str, dict[str, Any]] = {}
    for row in csv.DictReader(io.StringIO(txt)):
        eid = (row.get("工号") or "").strip()
        if not eid:
            continue
        out[eid] = {
            "req_days": int(row["应出勤工作日"]),
            "act_days": int(row["实际出勤工作日"]),
            "sick_days": int(row["病假天数"]),
            "pers_days": int(row["事假天数"]),
            "hire_date": (row.get("入职日期") or "").strip(),
            "leave_date": (row.get("离职日期") or "").strip(),
            "transfer_date": (row.get("调岗日期") or "").strip(),
            "q3_sales": _dec(row.get("Q3回款额")),
            "q2_refund": _dec(row.get("Q2退单额")),
            "q2_rate": _pct_dec(row.get("Q2原适用提成比例") or "0%"),
        }
    return out


def _parse_unused_annual_leave(workdir: Path) -> dict[str, int]:
    txt = read_text_any(workdir / "审批单据" / "离职与入职审批单.txt")
    out: dict[str, int] = {}
    sec = txt.split("二、11月离职员工")[-1]
    m_id = re.search(r"工号[：:]\s*(E\d{3})", sec)
    m_al = re.search(r"应休未休年假天数[：:]\s*(\d+)\s*天", sec)
    if m_id and m_al:
        out[m_id.group(1)] = int(m_al.group(1))
    return out


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    only_2025: bool = False,
    apply_rejected_draft: bool = False,
    apply_dec_future: bool = False,
    trust_cached_salary: bool = False,
    ignore_clawback_and_transfer: bool = False,
) -> None:
    _ = seed
    pol = _parse_policies(
        workdir,
        only_2025=only_2025,
        apply_rejected_draft=apply_rejected_draft,
        apply_dec_future=apply_dec_future,
    )
    emps, transfers = _parse_xlsx(workdir, trust_cached_salary=trust_cached_salary)
    att = _parse_attendance(workdir)
    al_map = _parse_unused_annual_leave(workdir)

    def dept_allow(dept: str) -> Decimal:
        val = pol["meal"] + pol["trans"]
        if dept == "研发部":
            val += pol["rd"]
        if dept == "运营部":
            val += pol["ops"]
        return val

    out_rows: list[list[str]] = []
    tot_base = tot_allow = tot_comm = tot_ded = tot_gross = D0

    for eid in sorted(emps.keys()):
        e = emps[eid]
        a = att[eid]
        sal = e["sal"] * pol["salary_raise_mult"]
        status = e["status"]

        if status == "月中调岗" and eid in transfers and not ignore_clawback_and_transfer:
            ti = transfers[eid]
            d1, d2 = Decimal(ti["d1"]), Decimal(ti["d2"])
            old_s = ti["old_sal"] * pol["salary_raise_mult"]
            new_s = ti["new_sal"] * pol["salary_raise_mult"]
            base_pay = _q2(old_s * d1 / pol["prorate_div"] + new_s * d2 / pol["prorate_div"])
            allow_pay = _q2(
                dept_allow(ti["old_dept"]) * d1 / WORKDAYS_NOV
                + dept_allow(ti["new_dept"]) * d2 / WORKDAYS_NOV
            )
            comm_pay = D0
            ded_pay = D0
        elif status == "试用期":
            d_on = Decimal(a["req_days"])
            base_pay = _q2(sal * pol["prob_rate"] * d_on / pol["prorate_div"])
            allow_pay = _q2(dept_allow(e["dept"]) * d_on / WORKDAYS_NOV)
            comm_pay = D0
            ded_pay = D0
        elif status == "月中离职":
            d_on = Decimal(a["req_days"])
            base_pay = _q2(sal * d_on / pol["prorate_div"])
            allow_pay = _q2(dept_allow(e["dept"]) * d_on / WORKDAYS_NOV)
            al_days = Decimal(al_map.get(eid, 0))
            comm_pay = _q2(sal / pol["leave_div"] * al_days * pol["al_mult"])
            ded_pay = D0
        else:
            # Normal or transfer-ignored fallback
            base_pay = _q2(sal)
            dept_use = e["dept"].split("→")[0]
            full_alw = dept_allow(dept_use)
            total_abs = a["sick_days"] + a["pers_days"]
            if total_abs > pol["allow_abs_thresh"]:
                allow_pay = _q2(full_alw * (WORKDAYS_NOV - Decimal(total_abs)) / WORKDAYS_NOV)
            else:
                allow_pay = _q2(full_alw)

            q3_c = _progressive(a["q3_sales"], pol["c1"], pol["c2"], pol["c3"])
            if a["q2_refund"] > 0 and not ignore_clawback_and_transfer:
                raw_claw = a["q2_refund"] * a["q2_rate"]
                if pol["claw_cap_rate"] is not None:
                    act_claw = min(raw_claw, sal * pol["claw_cap_rate"])
                else:
                    act_claw = raw_claw
                comm_pay = _q2(q3_c - act_claw)
            else:
                comm_pay = _q2(q3_c)

            daily = sal / pol["leave_div"]
            sd = a["sick_days"]
            if sd > 0:
                if pol["sick_tiered"]:
                    s1 = Decimal(min(sd, 3))
                    s2 = Decimal(max(sd - 3, 0))
                    r1_eff = D0 if pol["sick_waive_3"] else pol["sick_t1"]
                    sick_ded = daily * (s1 * r1_eff + s2 * pol["sick_t2"])
                else:
                    sick_ded = daily * Decimal(sd) * pol["sick_flat"]
            else:
                sick_ded = D0
            pers_ded = daily * Decimal(a["pers_days"])
            ded_pay = _q2(sick_ded + pers_ded)

        gross_pay = base_pay + allow_pay + comm_pay - ded_pay
        tot_base += base_pay
        tot_allow += allow_pay
        tot_comm += comm_pay
        tot_ded += ded_pay
        tot_gross += gross_pay
        out_rows.append([
            eid, e["name"],
            f"{base_pay:.2f}", f"{allow_pay:.2f}",
            f"{comm_pay:.2f}", f"{ded_pay:.2f}", f"{gross_pay:.2f}",
        ])

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["工号", "姓名", "基本工资", "补贴", "提成及调整", "考勤扣款", "应发合计"])
    w.writerows(out_rows)
    w.writerow([
        "合计", "",
        f"{tot_base:.2f}", f"{tot_allow:.2f}",
        f"{tot_comm:.2f}", f"{tot_ded:.2f}", f"{tot_gross:.2f}",
    ])
    (workdir / "11月薪资终稿.csv").write_text(buf.getvalue(), encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
