"""Independent reference solution for D03: parses ONLY files in workdir (never imports gen)."""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

YEAR = 2026
YEAR_END = dt.date(2026, 12, 31)


def _to_cents(s: str) -> int:
    d = Decimal(s.strip())
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _round_half_up_div(num: int, den: int) -> int:
    q, rem = divmod(num, den)
    return q + 1 if rem * 2 >= den else q


def _split_hamilton(total_cents: int, weights: list[tuple[int, int]]) -> dict[int, int]:
    active = [(rid, w) for rid, w in weights if w > 0]
    total_w = sum(w for _, w in active)
    base: dict[int, int] = {}
    rems: list[tuple[int, int]] = []
    for rid, w in active:
        q, rem = divmod(total_cents * w, total_w)
        base[rid] = q
        rems.append((rid, rem))
    left = total_cents - sum(base.values())
    rems.sort(key=lambda x: (-x[1], x[0]))
    for rid, _ in rems[:left]:
        base[rid] += 1
    return base


def _parse_agreement(workdir: Path) -> list[dict]:
    text = (workdir / "合租约定.md").read_text(encoding="utf-8")
    rms = []
    for ln in text.splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 5 or not cells[0].isdigit():
            continue
        rid = int(cells[0])
        name = cells[1]
        room = cells[2]
        m_in = re.search(r"\d{4}-\d{2}-\d{2}", cells[3])
        move_in = dt.date.fromisoformat(m_in.group(0))
        move_out = None
        if "未退租" not in cells[4]:
            m_out = re.search(r"\d{4}-\d{2}-\d{2}", cells[4])
            if m_out:
                move_out = dt.date.fromisoformat(m_out.group(0))
        rms.append({
            "id": rid,
            "name": name,
            "room": room,
            "has_ac": "空调分表" in room,
            "move_in": move_in,
            "move_out": move_out,
        })
    rms.sort(key=lambda x: x["id"])
    return rms


def _parse_tariff_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    e_sec, w_sec = text.split("二、居民阶梯水价", 1)
    # Electricity thresholds & prices
    m_e1 = re.search(r"第一档[^\n]*?0\s*[至~]\s*(\d+)\s*度", e_sec)
    m_e2 = re.search(r"第二档[^\n]*?(\d+)\s*度?\s*[至~]\s*(\d+)\s*度", e_sec)
    tier1_block = e_sec.split("第二档")[0]
    m_rp1 = re.search(r"峰[段电][^\n]*?(\d+\.\d+)\s*元/度", tier1_block)
    m_rv1 = re.search(r"谷[段电][^\n]*?(\d+\.\d+)\s*元/度", tier1_block)
    # Tier 2 & 3 surcharge
    sur_matches = re.findall(r"加价\s*(\d+\.\d+)\s*元", e_sec)
    # Water thresholds & prices
    m_w1 = re.search(r"第一档[^\n]*?0\s*[至~]\s*(\d+)\s*吨[^\n]*?(\d+\.\d+)\s*元/吨", w_sec)
    m_w2 = re.search(r"第二档[^\n]*?\d+\s*吨?\s*[至~]\s*(\d+)\s*吨[^\n]*?(\d+\.\d+)\s*元/吨", w_sec)
    m_w3 = re.search(r"第三档[^\n]*?超出\s*\d+\s*吨[^\n]*?(\d+\.\d+)\s*元/吨", w_sec)
    return {
        "e_t1": int(m_e1.group(1)),
        "e_t2": int(m_e2.group(2)),
        "r_p1": _to_cents(m_rp1.group(1)),
        "r_v1": _to_cents(m_rv1.group(1)),
        "d2": _to_cents(sur_matches[0]),
        "d3": _to_cents(sur_matches[1]),
        "w_t1": int(m_w1.group(1)),
        "w_t2": int(m_w2.group(1)),
        "w_r1": _to_cents(m_w1.group(2)),
        "w_r2": _to_cents(m_w2.group(2)),
        "w_r3": _to_cents(m_w3.group(1)),
    }


def _select_tariff(workdir: Path, use_old: bool) -> dict:
    if use_old:
        return _parse_tariff_file(workdir / "旧电价截图.txt")
    # Pick the notice effective in 2026
    for p in sorted(workdir.glob("*电价*.txt")):
        txt = p.read_text(encoding="utf-8")
        if "2026 年 1 月 1 日" in txt and "废止" in txt:
            return _parse_tariff_file(p)
    raise RuntimeError("No valid 2026 tariff notice found")


def _parse_swap_notice(workdir: Path) -> dict:
    text = (workdir / "物业换表通知.txt").read_text(encoding="utf-8")
    swap_date = dt.date.fromisoformat(re.search(r"更换日期[：:]\s*(\d{4}-\d{2}-\d{2})", text).group(1))
    old_end_p = int(re.search(r"旧表拆表截止读数（峰电）[：:]\s*(\d+)", text).group(1))
    old_end_v = int(re.search(r"旧表拆表截止读数（谷电）[：:]\s*(\d+)", text).group(1))
    new_start_p = int(re.search(r"新表装表起始底数[^：:]*峰电[^：:]*[：:]\s*(\d+)", text).group(1))
    new_start_v = int(re.search(r"新表装表起始底数[^：:]*谷电[^：:]*[：:]\s*(\d+)", text).group(1))
    return {
        "date": swap_date,
        "old_end_p": old_end_p,
        "old_end_v": old_end_v,
        "new_start_p": new_start_p,
        "new_start_v": new_start_v,
    }


def _parse_meters(workdir: Path) -> list[dict]:
    text = (workdir / "抄表记录.csv").read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    out = []
    for r in rows:
        out.append({
            "date": dt.date.fromisoformat(r["抄表日期"].strip()),
            "tot_p": int(r["总表峰电读数(度)"].strip()),
            "tot_v": int(r["总表谷电读数(度)"].strip()),
            "ac_p": int(r["主卧空调分表峰电读数(度)"].strip()),
            "ac_v": int(r["主卧空调分表谷电读数(度)"].strip()),
            "water": int(r["总水表读数(吨)"].strip()),
        })
    out.sort(key=lambda x: x["date"])
    return out


def _parse_chat_info(workdir: Path) -> dict:
    text = (workdir / "微信记录.txt").read_text(encoding="utf-8")
    # Identify repair amount confirmed as reimbursed by landlord and excluded from prepay
    reimbursed_amounts: set[int] = set()
    for m in re.finditer(r"不要算作\s*[^\s]+?\s*的已预付", text):
        # Grab surrounding line
        start = text.rfind("\n", 0, m.start()) + 1
        end = text.find("\n", m.end())
        line = text[start:end if end != -1 else len(text)]
        for amt in re.findall(r"(\d+\.\d{2})\s*元", line):
            reimbursed_amounts.add(_to_cents(amt))
    # Identify business trip mention (for wrong/exclude_business_trip.py simulation)
    trip = None
    m_trip = re.search(r"\]\s*([^\s：:]+)[：:][^\n]*?出差[^\n]*?(\d{4}-\d{2}-\d{2})\s*到\s*(\d{4}-\d{2}-\d{2})", text)
    if m_trip:
        trip = {
            "name": m_trip.group(1),
            "start": dt.date.fromisoformat(m_trip.group(2)),
            "end": dt.date.fromisoformat(m_trip.group(3)),
        }
    return {"reimbursed_amounts": reimbursed_amounts, "trip": trip}


def _parse_ledger(workdir: Path, chat_info: dict, include_landlord_advance: bool) -> tuple[int, dict[str, int]]:
    text = (workdir / "网费与预付账本.txt").read_text(encoding="utf-8")
    m_bb = re.search(r"宽带月费[：:]\s*(\d+\.\d+)\s*元/月", text)
    bb_monthly = _to_cents(m_bb.group(1))
    prepaid_by_name: dict[str, int] = {}
    for ln in text.splitlines():
        if "|" not in ln:
            continue
        parts = [c.strip() for c in ln.split("|")]
        if len(parts) < 5 or not re.match(r"^\d{4}-\d{2}-\d{2}$", parts[0]):
            continue
        payer = parts[1]
        cents = _to_cents(parts[3])
        remark = parts[4]
        if not include_landlord_advance:
            if "不计入合租预付" in remark or "房东已" in remark:
                continue
            if "见微信群" in remark and cents in chat_info["reimbursed_amounts"]:
                continue
        prepaid_by_name[payer] = prepaid_by_name.get(payer, 0) + cents
    return bb_monthly, prepaid_by_name


def _active_days(rm: dict, start_d: dt.date, end_d: dt.date, excluded_trip: dict | None = None) -> int:
    rm_start = rm["move_in"]
    rm_end = rm["move_out"] - dt.timedelta(days=1) if rm["move_out"] is not None else YEAR_END
    a = max(start_d, rm_start)
    b = min(end_d, rm_end)
    days = max(0, (b - a).days + 1)
    if excluded_trip and excluded_trip["name"] == rm["name"] and days > 0:
        ta = max(a, excluded_trip["start"])
        tb = min(b, excluded_trip["end"])
        days -= max(0, (tb - ta).days + 1)
    return days


def _tier_split(prev_cum: int, qty: int, t1: int, t2: int) -> tuple[int, int, int]:
    end_cum = prev_cum + qty
    q1 = max(0, min(end_cum, t1) - prev_cum)
    q2 = max(0, min(end_cum, t2) - max(prev_cum, t1))
    q3 = max(0, end_cum - max(prev_cum, t2))
    return q1, q2, q3


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_meter_swap: bool = False,
    period_not_annual_tier: bool = False,
    exclude_business_trip: bool = False,
    use_old_tariff: bool = False,
    ignore_submeter_deduct: bool = False,
    include_landlord_advance: bool = False,
) -> None:
    rms = _parse_agreement(workdir)
    ac_rm_id = next(rm["id"] for rm in rms if rm["has_ac"])
    tariff = _select_tariff(workdir, use_old=use_old_tariff)
    swap = _parse_swap_notice(workdir)
    meters = _parse_meters(workdir)
    chat_info = _parse_chat_info(workdir)
    bb_monthly, prepaid_by_name = _parse_ledger(workdir, chat_info, include_landlord_advance)
    excl_trip = chat_info["trip"] if exclude_business_trip else None

    elec = {rm["id"]: 0 for rm in rms}
    water = {rm["id"]: 0 for rm in rms}
    broadband = {rm["id"]: 0 for rm in rms}

    cum_e = 0
    cum_w = 0
    for i in range(1, len(meters)):
        prev_m = meters[i - 1]
        curr_m = meters[i]
        p_start = prev_m["date"] + dt.timedelta(days=1)
        p_end = curr_m["date"]

        tot_p = curr_m["tot_p"] - prev_m["tot_p"]
        tot_v = curr_m["tot_v"] - prev_m["tot_v"]
        w_qty = curr_m["water"] - prev_m["water"]

        if p_start <= swap["date"] <= p_end:
            if ignore_meter_swap:
                # Realistic mistake: sees new reading < old reading, assumes new meter started at 0 and ignores old tail
                ac_p = curr_m["ac_p"]
                ac_v = curr_m["ac_v"]
            else:
                ac_p = (swap["old_end_p"] - prev_m["ac_p"]) + (curr_m["ac_p"] - swap["new_start_p"])
                ac_v = (swap["old_end_v"] - prev_m["ac_v"]) + (curr_m["ac_v"] - swap["new_start_v"])
        else:
            ac_p = curr_m["ac_p"] - prev_m["ac_p"]
            ac_v = curr_m["ac_v"] - prev_m["ac_v"]

        if ignore_submeter_deduct:
            pub_p = tot_p
            pub_v = tot_v
        else:
            pub_p = tot_p - ac_p
            pub_v = tot_v - ac_v

        tot_q = tot_p + tot_v
        ac_q = ac_p + ac_v

        base_cum_e = 0 if period_not_annual_tier else cum_e
        _, eq2, eq3 = _tier_split(base_cum_e, tot_q, tariff["e_t1"], tariff["e_t2"])
        cum_e += tot_q

        surcharge = eq2 * tariff["d2"] + eq3 * tariff["d3"]
        ac_sur = _round_half_up_div(surcharge * ac_q, tot_q) if surcharge > 0 else 0
        pub_sur = surcharge if ignore_submeter_deduct else (surcharge - ac_sur)

        ac_cost = ac_p * tariff["r_p1"] + ac_v * tariff["r_v1"] + ac_sur
        pub_cost = pub_p * tariff["r_p1"] + pub_v * tariff["r_v1"] + pub_sur

        days_w = [(rm["id"], _active_days(rm, p_start, p_end, excl_trip)) for rm in rms]
        elec[ac_rm_id] += ac_cost
        for rid, c in _split_hamilton(pub_cost, days_w).items():
            elec[rid] += c

        base_cum_w = 0 if period_not_annual_tier else cum_w
        wq1, wq2, wq3 = _tier_split(base_cum_w, w_qty, tariff["w_t1"], tariff["w_t2"])
        cum_w += w_qty
        w_cost = wq1 * tariff["w_r1"] + wq2 * tariff["w_r2"] + wq3 * tariff["w_r3"]
        for rid, c in _split_hamilton(w_cost, days_w).items():
            water[rid] += c

    for month in range(1, 13):
        m_start = dt.date(YEAR, month, 1)
        m_end = dt.date(YEAR, month, calendar.monthrange(YEAR, month)[1])
        parts = [(rm["id"], 1) for rm in rms if _active_days(rm, m_start, m_end, excl_trip) >= 15]
        for rid, c in _split_hamilton(bb_monthly, parts).items():
            broadband[rid] += c

    lines = ["姓名,电费,水费,网费,已预付,应补退"]
    for rm in rms:
        rid = rm["id"]
        name = rm["name"]
        pre = prepaid_by_name.get(name, 0)
        net = elec[rid] + water[rid] + broadband[rid] - pre
        lines.append(
            f"{name},{elec[rid] / 100:.2f},{water[rid] / 100:.2f},"
            f"{broadband[rid] / 100:.2f},{pre / 100:.2f},{net / 100:.2f}"
        )
    (workdir / "结算.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
