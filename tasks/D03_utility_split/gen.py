"""Generator and constructive ground truth for D03: 合租全年水电与网费结算."""
from __future__ import annotations

import calendar
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, write

YEAR = 2026
YEAR_START = dt.date(2026, 1, 1)
YEAR_END = dt.date(2026, 12, 31)
INIT_DATE = dt.date(2025, 12, 31)

NAME_POOL = [
    "林知行", "周明远", "陈思瑶", "许嘉禾",
    "苏晚晴", "陆景川", "程安宁", "沈叙白",
    "顾清欢", "叶闻声", "方致远", "唐书意",
    "韩屿森", "夏知微", "宋清越", "贺临风",
]

REPAIR_ITEMS = [
    "厨房热水器主板更换维修费",
    "卫生间进水主阀漏水抢修费",
    "客厅入户电闸空开老化更换费",
    "阳台排水立管疏通维修费",
]


def round_half_up_cents(num: int, den: int) -> int:
    """Exact ROUND_HALF_UP for rational num / den (both positive ints)."""
    q, rem = divmod(num, den)
    if rem * 2 >= den:
        return q + 1
    return q


def split_largest_remainder(total_cents: int, weights: list[tuple[int, int]]) -> dict[int, int]:
    """Hamilton method (largest remainder) in integer cents. Tie-break by roommate id ascending."""
    active = [(rid, w) for rid, w in weights if w > 0]
    total_w = sum(w for _, w in active)
    assert total_w > 0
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


def _has_ambiguous_split(total_cents: int, weights: list[tuple[int, int]]) -> bool:
    """Return True if two roommates with different weights have nearly identical non-zero remainders."""
    active = [(rid, w) for rid, w in weights if w > 0]
    total_w = sum(w for _, w in active)
    left = total_cents - sum((total_cents * w) // total_w for _, w in active)
    if left == 0:
        return False
    rems = [(rid, w, (total_cents * w) % total_w) for rid, w in active]
    for i in range(len(rems)):
        for j in range(i + 1, len(rems)):
            _, w1, r1 = rems[i]
            _, w2, r2 = rems[j]
            if w1 != w2 and (r1 != 0 or r2 != 0) and abs(r1 - r2) * 10000 <= total_w:
                return True
    return False


def _active_days_in_range(rm: dict, start_incl: dt.date, end_incl: dt.date) -> int:
    """Count days in [start_incl, end_incl] when roommate rm is an active tenant."""
    rm_start = rm["move_in"]
    rm_end = rm["move_out"] - dt.timedelta(days=1) if rm["move_out"] is not None else YEAR_END
    a = max(start_incl, rm_start)
    b = min(end_incl, rm_end)
    return max(0, (b - a).days + 1)


def _tier_breakdown(prev_cum: int, qty: int, t1: int, t2: int) -> tuple[int, int, int]:
    """Split qty added onto prev_cum into (tier1_qty, tier2_qty, tier3_qty)."""
    end_cum = prev_cum + qty
    q1 = max(0, min(end_cum, t1) - prev_cum)
    q2 = max(0, min(end_cum, t2) - max(prev_cum, t1))
    q3 = max(0, end_cum - max(prev_cum, t2))
    assert q1 + q2 + q3 == qty
    return q1, q2, q3


def params(seed: int) -> dict:
    r = rng(seed, "params")
    names = r.sample(NAME_POOL, 4)

    # Roommate occupancy dates
    # RM1 (id=1, 主卧带独立空调分表): full year
    # RM2 (id=2, 次卧A): moves out mid-year on day 15 (excluded -> 14 days in that month < 15!)
    m2 = r.choice([7, 8])
    rm2_out = dt.date(YEAR, m2, 15)
    # RM3 (id=3, 次卧B): moves in mid-year with exact 15 days remaining in that month (>= 15!)
    m3 = r.choice([2, 3, 4])
    m3_days = calendar.monthrange(YEAR, m3)[1]
    rm3_in = dt.date(YEAR, m3, m3_days - 14)  # e.g. Mar 17 -> 15 days inclusive
    # RM4 (id=4, 次卧C): full year, takes a 17-day business trip in Oct (red herring!)
    trip_month = 10
    trip_start = dt.date(YEAR, trip_month, r.randint(4, 9))
    trip_end = trip_start + dt.timedelta(days=16)  # 17 days inclusive -> 31-17=14 < 15 if wrongly excluded!

    roommates = [
        {"id": 1, "name": names[0], "room": "主卧（带独立空调分表）", "move_in": YEAR_START, "move_out": None, "has_ac": True},
        {"id": 2, "name": names[1], "room": "次卧A", "move_in": YEAR_START, "move_out": rm2_out, "has_ac": False},
        {"id": 3, "name": names[2], "room": "次卧B", "move_in": rm3_in, "move_out": None, "has_ac": False},
        {"id": 4, "name": names[3], "room": "次卧C", "move_in": YEAR_START, "move_out": None, "has_ac": False},
    ]

    # Current valid 2026 tariff (integer cents per unit)
    e_t1 = r.choice([2800, 3000, 3120])
    e_t2 = e_t1 + r.choice([1400, 1500, 1680])
    r_p1 = r.choice([61, 62, 63, 64])        # 0.61~0.64 元/度
    r_v1 = r.choice([30, 31, 32, 33])        # 0.30~0.33 元/度
    d2 = r.choice([5, 6])                    # +0.05 or +0.06 元/度
    d3 = r.choice([30, 32])                  # +0.30 or +0.32 元/度

    w_t1 = r.choice([160, 180])
    w_t2 = w_t1 + 80
    w_r1 = r.choice([410, 420, 440])         # 4.10~4.40 元/吨
    w_r2 = w_r1 + 160                        # +1.60 元/吨
    w_r3 = w_r1 + 340                        # +3.40 元/吨

    # Obsolete 2024 tariff (red herring!)
    old_tariff = {
        "e_t1": e_t1 - 400,
        "e_t2": e_t2 - 600,
        "r_p1": r_p1 - 5,
        "r_v1": r_v1 - 3,
        "d2": 5,
        "d3": 25,
        "w_t1": w_t1 - 20,
        "w_t2": w_t2 - 20,
        "w_r1": w_r1 - 40,
        "w_r2": w_r2 - 50,
        "w_r3": w_r3 - 60,
    }

    tariff = {
        "e_t1": e_t1, "e_t2": e_t2,
        "r_p1": r_p1, "r_v1": r_v1, "d2": d2, "d3": d3,
        "w_t1": w_t1, "w_t2": w_t2,
        "w_r1": w_r1, "w_r2": w_r2, "w_r3": w_r3,
    }

    broadband_monthly_cents = r.choice([10900, 11900, 12900, 13900])

    # 7 irregular meter reading periods covering 2026-01-01 .. 2026-12-31
    # Note: Period 6 covers all of October (so RM4's Oct trip falls squarely in Period 6)
    read_dates = [
        INIT_DATE,
        dt.date(YEAR, 2, r.randint(15, 21)),
        dt.date(YEAR, 4, r.randint(9, 16)),
        dt.date(YEAR, 5, r.randint(23, 29)),
        dt.date(YEAR, 7, r.randint(18, 24)),
        dt.date(YEAR, 9, r.randint(8, 15)),
        dt.date(YEAR, 11, r.randint(3, 9)),
        YEAR_END,
    ]
    swap_period_idx = 3  # 0-based -> Period 4 (May 2x ~ Jul 2x)
    swap_date = dt.date(YEAR, 6, r.randint(14, 21))

    # Initial meter readings on 2025-12-31
    init_total_p = r.randint(12000, 18000)
    init_total_v = r.randint(6000, 9500)
    init_ac_p = r.randint(1100, 1600)
    init_ac_v = r.randint(520, 780)
    init_water = r.randint(420, 680)

    # Target annual electricity > e_t2 + 550 (so all 3 tiers trigger), each period < e_t1 - 800
    # 7 periods: winter, spring, late-spring, summer-swap, late-summer, autumn, winter-end
    base_pub_p = [290, 270, 280, 340, 350, 290, 310]
    base_pub_v = [165, 155, 160, 195, 200, 165, 180]
    base_ac_p = [210, 65, 95, 310, 320, 85, 230]
    base_ac_v = [115, 35, 50, 165, 175, 45, 125]
    base_water = [28, 30, 31, 38, 36, 29, 32]

    # Scale slightly if e_t2 is larger so we comfortably reach Tier 3
    scale_extra = max(0, (e_t2 + 650) - (sum(base_pub_p) + sum(base_pub_v) + sum(base_ac_p) + sum(base_ac_v)))
    extra_per_p = (scale_extra + 6) // 7

    periods: list[dict] = []
    cur_tot_p, cur_tot_v = init_total_p, init_total_v
    cur_ac_p, cur_ac_v = init_ac_p, init_ac_v
    cur_water = init_water
    cum_e = 0
    cum_w = 0
    swap_info: dict = {}

    for i in range(7):
        start_d = read_dates[i] + dt.timedelta(days=1)
        end_d = read_dates[i + 1]
        pub_p = base_pub_p[i] + extra_per_p // 2 + r.randint(-15, 25)
        pub_v = base_pub_v[i] + (extra_per_p - extra_per_p // 2) + r.randint(-10, 20)
        ac_p = base_ac_p[i] + r.randint(-12, 18)
        ac_v = base_ac_v[i] + r.randint(-8, 12)
        w_qty = base_water[i] + r.randint(-2, 4)

        days_w = [(rm["id"], _active_days_in_range(rm, start_d, end_d)) for rm in roommates]

        # Nudge pub_p / w_qty slightly if needed to eliminate any half-cent or float remainder ambiguity
        while True:
            tot_p = pub_p + ac_p
            tot_v = pub_v + ac_v
            tot_q = tot_p + tot_v
            ac_q = ac_p + ac_v
            _, q2, q3 = _tier_breakdown(cum_e, tot_q, e_t1, e_t2)
            surcharge_cents = q2 * d2 + q3 * d3
            # Check ac_surcharge not near exact half-cent
            half_ok = True
            if surcharge_cents > 0:
                frac_milli = ((surcharge_cents * ac_q * 1000) // tot_q) % 1000
                if 485 <= frac_milli <= 515:
                    half_ok = False
            ac_sur = round_half_up_cents(surcharge_cents * ac_q, tot_q) if surcharge_cents > 0 else 0
            pub_sur = surcharge_cents - ac_sur
            pub_cost_cents = pub_p * r_p1 + pub_v * r_v1 + pub_sur
            if half_ok and not _has_ambiguous_split(pub_cost_cents, days_w):
                break
            pub_p += 1

        while True:
            wq1, wq2, wq3 = _tier_breakdown(cum_w, w_qty, w_t1, w_t2)
            water_cents = wq1 * w_r1 + wq2 * w_r2 + wq3 * w_r3
            if not _has_ambiguous_split(water_cents, days_w):
                break
            w_qty += 1

        cum_e += tot_p + tot_v
        cum_w += w_qty

        cur_tot_p += tot_p
        cur_tot_v += tot_v
        cur_water += w_qty

        if i == swap_period_idx:
            pre_p = ac_p * 2 // 5
            pre_v = ac_v * 2 // 5
            post_p = ac_p - pre_p
            post_v = ac_v - pre_v
            old_end_p = cur_ac_p + pre_p
            old_end_v = cur_ac_v + pre_v
            new_start_p = r.randint(9, 18)
            new_start_v = r.randint(4, 11)
            cur_ac_p = new_start_p + post_p
            cur_ac_v = new_start_v + post_v
            swap_info = {
                "date": swap_date,
                "period_idx": i,
                "old_end_p": old_end_p,
                "old_end_v": old_end_v,
                "new_start_p": new_start_p,
                "new_start_v": new_start_v,
                "old_meter_no": f"AC-2021-{r.randint(1040, 8920)}",
                "new_meter_no": f"AC-2026-{r.randint(2010, 9890)}",
            }
        else:
            cur_ac_p += ac_p
            cur_ac_v += ac_v

        periods.append({
            "idx": i + 1,
            "start": start_d,
            "end": end_d,
            "tot_p_inc": tot_p, "tot_v_inc": tot_v,
            "ac_p_inc": ac_p, "ac_v_inc": ac_v,
            "pub_p_inc": pub_p, "pub_v_inc": pub_v,
            "water_inc": w_qty,
            "tot_p_read": cur_tot_p, "tot_v_read": cur_tot_v,
            "ac_p_read": cur_ac_p, "ac_v_read": cur_ac_v,
            "water_read": cur_water,
            "is_swap": (i == swap_period_idx),
        })

    # Verify core difficulty assertions
    assert cum_e > e_t2 + 200, f"cum_e={cum_e} did not cross tier 2 {e_t2}"
    assert cum_w > w_t1 + 25, f"cum_w={cum_w} did not cross water tier 1 {w_t1}"
    assert all((p["tot_p_inc"] + p["tot_v_inc"]) < e_t1 for p in periods)
    assert all(p["water_inc"] < w_t1 for p in periods)
    assert periods[swap_period_idx]["ac_p_read"] < periods[swap_period_idx - 1]["ac_p_read"]
    assert periods[swap_period_idx]["ac_v_read"] < periods[swap_period_idx - 1]["ac_v_read"]

    # Build prepayments + landlord red herring advances
    # RM1 pays annual broadband upfront + initial float -> typically gets refund or owes little
    # RM2, RM3, RM4 pay partial floats/bills -> calibrated after computing exact costs below
    annual_bb = broadband_monthly_cents * 12
    repair_item = r.choice(REPAIR_ITEMS)
    repair_payer_id = r.choice([2, 4])
    repair_amount_cents = r.choice([36000, 38000, 42000, 46000])
    prop_fee_cents = r.choice([120000, 138000, 144000])
    prop_payer_id = 1

    # Construct genuine prepayment entries (guaranteed mix of positive & negative net settlements)
    prepay_entries = [
        {"date": dt.date(YEAR, 1, 3), "rid": 1, "item": "2026年度宽带包年费用代缴（12个月）", "cents": annual_bb,
         "counts": True, "remark": "已缴至运营商，计入预付"},
        {"date": dt.date(YEAR, 1, 5), "rid": 1, "item": "年初水电周转金", "cents": r.choice([80000, 90000, 100000]),
         "counts": True, "remark": "合租公共账户预存"},
        {"date": dt.date(YEAR, 1, 5), "rid": 2, "item": "年初水电周转金", "cents": r.choice([50000, 60000]),
         "counts": True, "remark": "合租公共账户预存"},
        {"date": dt.date(YEAR, 1, 6), "rid": 4, "item": "年初水电周转金", "cents": r.choice([50000, 60000]),
         "counts": True, "remark": "合租公共账户预存"},
        {"date": rm3_in + dt.timedelta(days=1), "rid": 3, "item": "入住水电周转金",
         "cents": r.choice([120000, 130000, 140000]), "counts": True, "remark": "搬入时预存，多退少补"},
        {"date": dt.date(YEAR, 4, 20), "rid": prop_payer_id, "item": "代缴房屋2026年度物业管理费",
         "cents": prop_fee_cents, "counts": False,
         "remark": "按租房合同由房东承担，房东已于4月22日转账结清，不计入合租预付"},
        {"date": dt.date(YEAR, 5, 28), "rid": 1, "item": "代缴供电局4-5月电费账单",
         "cents": r.choice([65000, 72000, 78000]), "counts": True, "remark": "电网App代缴，计入预付"},
        {"date": dt.date(YEAR, 6, 12), "rid": repair_payer_id, "item": repair_item,
         "cents": repair_amount_cents, "counts": False,
         "remark": "临时垫付维修，是否归房东承担见微信群后续确认"},
        {"date": dt.date(YEAR, 7, 25), "rid": 4, "item": "代缴自来水公司夏季水费",
         "cents": r.choice([32000, 38000, 42000]), "counts": True, "remark": "水务账单代缴，计入预付"},
        {"date": dt.date(YEAR, 9, 18), "rid": 3, "item": "代缴供电局秋季电费账单",
         "cents": r.choice([55000, 62000, 68000]), "counts": True, "remark": "电网App代缴，计入预付"},
    ]
    prepay_entries.sort(key=lambda e: (e["date"], e["rid"], e["item"]))

    return {
        "seed": seed,
        "roommates": roommates,
        "tariff": tariff,
        "old_tariff": old_tariff,
        "broadband_monthly_cents": broadband_monthly_cents,
        "init_readings": {
            "date": INIT_DATE,
            "tot_p": init_total_p, "tot_v": init_total_v,
            "ac_p": init_ac_p, "ac_v": init_ac_v,
            "water": init_water,
        },
        "periods": periods,
        "swap_info": swap_info,
        "trip": {
            "rid": 4,
            "start": trip_start,
            "end": trip_end,
            "days": (trip_end - trip_start).days + 1,
            "city": r.choice(["沧宁市", "青岚市", "南溪市", "临川县"]),
        },
        "prepay_entries": prepay_entries,
        "repair_red_herring": {
            "rid": repair_payer_id,
            "item": repair_item,
            "cents": repair_amount_cents,
            "paid_date": dt.date(YEAR, 6, 12),
            "reimb_date": dt.date(YEAR, 6, 15),
        },
        "address": f"云川市锦湖区梧桐里社区 {r.randint(2, 18)} 栋 {r.randint(1, 3)} 单元 {r.randint(4, 18)}0{r.randint(1, 4)} 室",
    }


def truth(seed: int) -> dict:
    """Constructively compute exact cent-level ground truth from params(seed)."""
    p = params(seed)
    rms = p["roommates"]
    t = p["tariff"]

    elec = {rm["id"]: 0 for rm in rms}
    water = {rm["id"]: 0 for rm in rms}
    broadband = {rm["id"]: 0 for rm in rms}
    prepaid = {rm["id"]: 0 for rm in rms}

    # 1. Electricity & Water across the 7 meter reading periods
    cum_e = 0
    cum_w = 0
    for per in p["periods"]:
        days_w = [(rm["id"], _active_days_in_range(rm, per["start"], per["end"])) for rm in rms]

        tot_q = per["tot_p_inc"] + per["tot_v_inc"]
        ac_q = per["ac_p_inc"] + per["ac_v_inc"]
        _, eq2, eq3 = _tier_breakdown(cum_e, tot_q, t["e_t1"], t["e_t2"])
        cum_e += tot_q

        surcharge_cents = eq2 * t["d2"] + eq3 * t["d3"]
        ac_surcharge = round_half_up_cents(surcharge_cents * ac_q, tot_q) if surcharge_cents > 0 else 0
        pub_surcharge = surcharge_cents - ac_surcharge

        ac_base = per["ac_p_inc"] * t["r_p1"] + per["ac_v_inc"] * t["r_v1"]
        pub_base = per["pub_p_inc"] * t["r_p1"] + per["pub_v_inc"] * t["r_v1"]

        ac_cost = ac_base + ac_surcharge
        pub_cost = pub_base + pub_surcharge

        elec[1] += ac_cost
        pub_split = split_largest_remainder(pub_cost, days_w)
        for rid, c in pub_split.items():
            elec[rid] += c

        wq1, wq2, wq3 = _tier_breakdown(cum_w, per["water_inc"], t["w_t1"], t["w_t2"])
        cum_w += per["water_inc"]
        w_cost = wq1 * t["w_r1"] + wq2 * t["w_r2"] + wq3 * t["w_r3"]
        w_split = split_largest_remainder(w_cost, days_w)
        for rid, c in w_split.items():
            water[rid] += c

    # 2. Broadband across 12 natural months (participate iff active days >= 15 in that month)
    bb_m = p["broadband_monthly_cents"]
    for month in range(1, 13):
        m_start = dt.date(YEAR, month, 1)
        m_end = dt.date(YEAR, month, calendar.monthrange(YEAR, month)[1])
        participants = [(rm["id"], 1) for rm in rms if _active_days_in_range(rm, m_start, m_end) >= 15]
        bb_split = split_largest_remainder(bb_m, participants)
        for rid, c in bb_split.items():
            broadband[rid] += c

    # 3. Prepayments (only entries with counts=True)
    for e in p["prepay_entries"]:
        if e["counts"]:
            prepaid[e["rid"]] += e["cents"]

    rows = {}
    for rm in rms:
        rid = rm["id"]
        net = elec[rid] + water[rid] + broadband[rid] - prepaid[rid]
        rows[rm["name"]] = {
            "id": rid,
            "name": rm["name"],
            "elec": elec[rid],
            "water": water[rid],
            "broadband": broadband[rid],
            "prepaid": prepaid[rid],
            "net": net,
        }

    # Ensure at least one roommate owes money (>0) and at least one gets a refund (<0)
    nets = [v["net"] for v in rows.values()]
    assert any(x > 0 for x in nets) and any(x < 0 for x in nets), nets
    return {"rows": rows, "order": [rm["name"] for rm in rms]}


def _fmt_yuan(cents: int) -> str:
    return f"{Decimal(cents) / Decimal(100):.2f}"


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    rms = p["roommates"]
    by_id = {rm["id"]: rm for rm in rms}
    t = p["tariff"]
    ot = p["old_tariff"]
    sw = p["swap_info"]
    tr = p["trip"]
    rep = p["repair_red_herring"]

    # 1. 合租约定.md
    rm_rows = []
    for rm in rms:
        out_str = rm["move_out"].isoformat() if rm["move_out"] else "未退租（结算至 2026-12-31 含当日）"
        rm_rows.append(f"| {rm['id']} | {rm['name']} | {rm['room']} | {rm['move_in'].isoformat()} | {out_str} |")
    rm_table = "\n".join(rm_rows)

    agreement = f"""# 2026 年度合租水电与宽带费用分摊约定

房屋地址：{p['address']}
结算周期：2026 年 1 月 1 日至 2026 年 12 月 31 日（全年 365 天）

## 一、室友名单与租期

| 室友编号 | 姓名 | 房间 | 入住日期 | 搬离（退租）日期 |
|---|---|---|---|---|
{rm_table}

## 二、在住天数计算规则

1. **入住与退租边界**：入住日期**当天计入**在住天数；搬离（退租）日期**当天不计入**在住天数。全年未退租者结算至 **2026-12-31（含当日）**。
2. **短期离屋不减免**：室友因短期出差、旅游、探亲、回家过节等原因临时不在屋但未办理正式退租的，**不扣减在住天数**，水费、电费、宽带费均照常参与分摊。
3. **抄表周期对应天数**：`抄表记录.csv` 中每条记录均为抄表当日 24:00 的表盘读数（其中 `2025-12-31` 为 2026 年度期初底数）。每个抄表周期覆盖**上次抄表次日（含）至本次抄表当日（含）**。某室友在该抄表周期内的在住天数，即为该周期所含自然日中该室友处于在住状态的天数。

## 三、电费分摊规则

本户电费按现行有效电价通知执行「**年度累计阶梯 + 峰谷分时电价**」（以供电部门最新生效通知为准，旧版已废止通知不再适用）：

1. **总表与主卧空调分表关系**：主卧装有独立峰谷空调分表，该分表串联在户内总电表之后，其电量**已包含在总电表峰、谷读数内**。每个抄表周期须先计算主卧空调分表的峰电增量 $P_{{\\text{{空}}}}$ 与谷电增量 $V_{{\\text{{空}}}}$（若周期内发生换表，须依据物业换表通知将旧表拆表前增量与新表装表后增量合并计算），再从总电表对应峰、谷增量 $P_{{\\text{{总}}}}$、$V_{{\\text{{总}}}}$ 中扣除，得到公用峰电 $P_{{\\text{{公}}}} = P_{{\\text{{总}}}} - P_{{\\text{{空}}}}$、公用谷电 $V_{{\\text{{公}}}} = V_{{\\text{{总}}}} - V_{{\\text{{空}}}}$。
2. **基础峰谷电费**：按现行第一档峰、谷单价分别计算：
   - 主卧空调基础电费（由 {by_id[1]['name']} 独自承担）= $P_{{\\text{{空}}}} \\times \\text{{一档峰价}} + V_{{\\text{{空}}}} \\times \\text{{一档谷价}}$
   - 公用基础电费 = $P_{{\\text{{公}}}} \\times \\text{{一档峰价}} + V_{{\\text{{公}}}} \\times \\text{{一档谷价}}$
3. **年度累计阶梯加价**：按总电表自 2026-01-01 起的**年度累计总用电量**（峰+谷合计）逐周期判定本周期内落入二档、三档的电量，乘以二档、三档每度加价标准，得到本周期阶梯加价总额 $S$。
   - 若本周期 $S > 0$，按本周期电量占比在主卧空调与公用电之间拆分：
     - 主卧空调分担阶梯加价 = $S \\times \\frac{{Q_{{\\text{{空}}}}}}{{Q_{{\\text{{总}}}}}}$（其中 $Q_{{\\text{{空}}}} = P_{{\\text{{空}}}} + V_{{\\text{{空}}}}$，$Q_{{\\text{{总}}}} = P_{{\\text{{总}}}} + V_{{\\text{{总}}}}$），按分四舍五入（`ROUND_HALF_UP`）后由 {by_id[1]['name']} 承担；
     - 公用阶梯加价 = $S - \\text{{主卧空调分担阶梯加价}}$。
4. **公用电费分摊**：每周期公用电费（公用基础电费 + 公用阶梯加价），按该周期内各室友实际在住天数比例分摊。

## 四、水费分摊规则

1. 水费按现行有效通知执行**年度累计阶梯水价**，按总水表自 2026-01-01 起的年度累计用水量逐周期计算每周期水费。
2. 每周期水费按该周期内各室友实际在住天数比例分摊。

## 五、宽带网费分摊规则

1. 宽带费按自然月（2026 年 1 月至 12 月，每月固定月费见 `网费与预付账本.txt`）结算。
2. 某室友在某一自然月内**在住天数满 15 天（含 15 天）**的，参与该月宽带费等额均摊；当月在住不足 15 天的，不参与该月宽带费分摊。

## 六、预付核销与尾差处理

1. 仅室友为本户水费、电费、宽带费预先存入或代缴的款项计入「已预付」；属于房东承担（如房屋设施维修、年度物业费等）且已由房东单独报销结清的垫付款，不计入室友预付，也不参与室友分摊。
2. **尾差分配（最大余数法）**：每周期公用电费、每周期水费及每个自然月宽带费分摊至个人时，均采用**最大余数法**精确到分（0.01 元）——每人先按精确份额向下取整到分，剩余的若干个 0.01 元按舍去小数部分从大到小依次每人加 0.01 元；若余数完全相等，则按**室友编号从小到大（1 → 2 → 3 → 4）**优先分配。
3. 年底最终结清公式：`应补退 = 电费 + 水费 + 网费 - 已预付`（正数为应补交金额，负数为应退回金额）。

全体室友签字确认：{by_id[1]['name']}、{by_id[2]['name']}、{by_id[3]['name']}、{by_id[4]['name']}
签约日期：2026-01-02（{by_id[3]['name']} 于 {by_id[3]['move_in'].isoformat()} 入住补签）
"""
    write(workdir / "合租约定.md", agreement)

    # 2. 抄表记录.csv
    init_r = p["init_readings"]
    csv_lines = [
        "抄表日期,总表峰电读数(度),总表谷电读数(度),主卧空调分表峰电读数(度),主卧空调分表谷电读数(度),总水表读数(吨),备注",
        f"{init_r['date'].isoformat()},{init_r['tot_p']},{init_r['tot_v']},{init_r['ac_p']},{init_r['ac_v']},{init_r['water']},2026年度期初底数（当日24:00）",
    ]
    for per in p["periods"]:
        if per["is_swap"]:
            note = "当日24:00抄表（本周期内主卧空调分表已更换新表，详见物业换表通知）"
        elif per["end"] == YEAR_END:
            note = "2026年度末终表读数（当日24:00）"
        else:
            note = "当日24:00抄表"
        csv_lines.append(
            f"{per['end'].isoformat()},{per['tot_p_read']},{per['tot_v_read']},"
            f"{per['ac_p_read']},{per['ac_v_read']},{per['water_read']},{note}"
        )
    write(workdir / "抄表记录.csv", "\n".join(csv_lines) + "\n")

    # 3. 电价通知_2026.txt (VALID)
    notice_2026 = f"""云川市发展改革委 / 云川供电公司 / 云川水务集团 联合通知
文件号：云发改价〔2025〕118 号
发布日期：2025 年 12 月 18 日

关于执行 2026 年度居民生活用电（峰谷阶梯）及居民用水阶梯价格的通知

全市各居民用户、物业服务企业：
经市政府批准，自 **2026 年 1 月 1 日 0 时起**，本市居民生活用电（已开通峰谷分时电价户）及居民生活用水统一执行以下新标准，原《2024 年居民峰谷阶梯水电价标准通知》（云发改价〔2024〕62 号）自 2026 年 1 月 1 日起同时废止。

一、居民峰谷阶梯电价（按自然年度累计总用电量分档）
1. 第一档：年累计用电量 0 至 {t['e_t1']} 度（含 {t['e_t1']} 度）
   - 峰段单价（08:00–22:00）：{_fmt_yuan(t['r_p1'])} 元/度
   - 谷段单价（22:00–次日08:00）：{_fmt_yuan(t['r_v1'])} 元/度
2. 第二档：年累计用电量超出 {t['e_t1']} 度至 {t['e_t2']} 度（含 {t['e_t2']} 度）部分
   - 在第一档峰、谷单价基础上，每度统一加价 {_fmt_yuan(t['d2'])} 元
   - （即二档峰段 {_fmt_yuan(t['r_p1'] + t['d2'])} 元/度，二档谷段 {_fmt_yuan(t['r_v1'] + t['d2'])} 元/度）
3. 第三档：年累计用电量超出 {t['e_t2']} 度以上部分
   - 在第一档峰、谷单价基础上，每度统一加价 {_fmt_yuan(t['d3'])} 元
   - （即三档峰段 {_fmt_yuan(t['r_p1'] + t['d3'])} 元/度，三档谷段 {_fmt_yuan(t['r_v1'] + t['d3'])} 元/度）

计费说明：每月/每抄表周期先按第一档峰、谷电价计算全部峰、谷基础电费；再按当年 1 月 1 日起累计总用电量（峰+谷）超出第一、二档基数的部分，分别乘以第二、三档统一加价标准计收阶梯加价。

二、居民阶梯水价（按自然年度累计用水量分档）
1. 第一档：年累计用水量 0 至 {t['w_t1']} 吨（含 {t['w_t1']} 吨）：{_fmt_yuan(t['w_r1'])} 元/吨
2. 第二档：年累计用水量超出 {t['w_t1']} 吨至 {t['w_t2']} 吨（含 {t['w_t2']} 吨）：{_fmt_yuan(t['w_r2'])} 元/吨
3. 第三档：年累计用水量超出 {t['w_t2']} 吨以上：{_fmt_yuan(t['w_r3'])} 元/吨

特此通知。
"""
    write(workdir / "电价通知_2026.txt", notice_2026)

    # 4. 旧电价截图.txt (RED HERRING - OBSOLETE 2024 TARIFF)
    notice_2024 = f"""【手机相册 OCR 识别文本——社区公告栏旧截图】
云川市居民生活水电阶梯价格标准（云发改价〔2024〕62 号）
发布日期：2024 年 6 月 15 日
执行时间：自 2024 年 7 月 1 日起执行

一、居民峰谷阶梯电价（按年度累计）
- 第一档（0 ~ {ot['e_t1']} 度）：峰电 {_fmt_yuan(ot['r_p1'])} 元/度，谷电 {_fmt_yuan(ot['r_v1'])} 元/度
- 第二档（{ot['e_t1']} ~ {ot['e_t2']} 度）：每度加价 {_fmt_yuan(ot['d2'])} 元（峰 {_fmt_yuan(ot['r_p1'] + ot['d2'])} / 谷 {_fmt_yuan(ot['r_v1'] + ot['d2'])}）
- 第三档（超出 {ot['e_t2']} 度）：每度加价 {_fmt_yuan(ot['d3'])} 元（峰 {_fmt_yuan(ot['r_p1'] + ot['d3'])} / 谷 {_fmt_yuan(ot['r_v1'] + ot['d3'])}）

二、居民阶梯水价（按年度累计）
- 第一档（0 ~ {ot['w_t1']} 吨）：{_fmt_yuan(ot['w_r1'])} 元/吨
- 第二档（{ot['w_t1']} ~ {ot['w_t2']} 吨）：{_fmt_yuan(ot['w_r2'])} 元/吨
- 第三档（超出 {ot['w_t2']} 吨）：{_fmt_yuan(ot['w_r3'])} 元/吨
"""
    write(workdir / "旧电价截图.txt", notice_2024)

    # 5. 物业换表通知.txt
    swap_notice = f"""梧桐里社区物业服务中心 · 户内分表更换确认单

工单编号：WY-{YEAR}-{seed + 317:04d}
房屋地址：{p['address']}
更换日期：{sw['date'].isoformat()}
更换位置：主卧独立空调峰谷分表（注：该分表串联于户内总电表下级，不影响户内总电表计量）
更换原因：原分表液晶背光及脉冲计数偶发卡顿，经电工现场检测核验后整表更换。

表计交接读数核验（现场拍照留存，租户代表 {by_id[1]['name']} 确认）：
- 旧表编号：{sw['old_meter_no']}
  - 旧表拆表截止读数（峰电）：{sw['old_end_p']} 度
  - 旧表拆表截止读数（谷电）：{sw['old_end_v']} 度
- 新表编号：{sw['new_meter_no']}
  - 新表装表起始底数（出厂校验底数，峰电）：{sw['new_start_p']} 度
  - 新表装表起始底数（出厂校验底数，谷电）：{sw['new_start_v']} 度

核算提醒：计算本抄表周期主卧空调分表用电量时，应将「旧表拆表截止读数 - 上次抄表读数」与「本次抄表读数 - 新表装表起始底数」两段增量相加，切勿直接用新表读数减旧表读数。

物业维修员：王师傅
租户签收：{by_id[1]['name']}
日期：{sw['date'].isoformat()}
"""
    write(workdir / "物业换表通知.txt", swap_notice)

    # 6. 网费与预付账本.txt
    ledger_lines = [
        "# 2026 年度宽带套餐与室友预付/代垫流水账本",
        "",
        "## 一、宽带套餐信息",
        f"- 运营商套餐：云川宽带 500M 家庭包月（按自然月分摊，当月在住满 15 天含以上参与均摊）",
        f"- 宽带月费：{_fmt_yuan(p['broadband_monthly_cents'])} 元/月（2026 年 1 月至 12 月，共 12 个月，全年合计 {_fmt_yuan(p['broadband_monthly_cents'] * 12)} 元）",
        "",
        "## 二、全年付款与代垫记录",
        "日期 | 付款人 | 事项 | 金额(元) | 备注",
        "---|---|---|---|---",
    ]
    for e in p["prepay_entries"]:
        ledger_lines.append(
            f"{e['date'].isoformat()} | {by_id[e['rid']]['name']} | {e['item']} | {_fmt_yuan(e['cents'])} | {e['remark']}"
        )
    ledger_lines += [
        "",
        "（另注：每位室友入住时直接交给房东的房屋押金各 2500.00 元，由房东在退租验收时单独退还，不入本水电预付账本。）",
    ]
    write(workdir / "网费与预付账本.txt", "\n".join(ledger_lines) + "\n")

    # 7. 微信记录.txt (Rich with realistic red herrings, all cleanly resolved!)
    rm1, rm2, rm3, rm4 = by_id[1]["name"], by_id[2]["name"], by_id[3]["name"], by_id[4]["name"]
    rep_payer = by_id[rep["rid"]]["name"]
    swap_per = p["periods"][sw["period_idx"]]

    rm2_out = by_id[2]["move_out"]
    rm2_eve = rm2_out - dt.timedelta(days=1)
    rm2_msg = f"""[{rm2_eve.isoformat()} 21:05] {rm2}：我明天（{rm2_out.isoformat()}）上午搬家退租，钥匙放玄关鞋柜上了。按咱们约定，搬离当天不算在住天数，那我 {rm2_out.month} 月只住了 14 天，不满 15 天，这个月宽带费就不用摊了吧？
[{rm2_eve.isoformat()} 21:11] {rm1}：对的，按《合租约定.md》入住当天算、搬离当天不算，你 {rm2_out.month} 月住了 14 天，没满 15 天，不摊 {rm2_out.month} 月网费，水电按实际在住天数摊。祝新家顺利！"""

    swap_chat_date = swap_per["end"] + dt.timedelta(days=2)
    swap_msg = f"""[{swap_chat_date.isoformat()} 11:20] {rm3}：我刚看了一眼 {swap_per['end'].month} 月抄表记录，主卧空调分表峰电怎么才 {swap_per['ac_p_read']} 度，比 {p['periods'][sw['period_idx'] - 1]['end'].month} 月那次还小了一千多度？是不是抄表员写错数了？
[{swap_chat_date.isoformat()} 11:24] {rm1}：没抄错！6 月 {sw['date'].day} 号空调分表坏了物业来换了块新表，旧表拆下来峰电停在 {sw['old_end_p']}、谷电停在 {sw['old_end_v']}，新表出厂带底数峰 {sw['new_start_p']}、谷 {sw['new_start_v']}，物业开的《物业换表通知.txt》我都放文件夹里了。"""

    mid_blocks = sorted([(rm2_eve, rm2_msg), (swap_chat_date, swap_msg)], key=lambda x: x[0])
    mid_chat = "\n\n".join(b for _, b in mid_blocks)

    trip_chat_date = tr["end"] + dt.timedelta(days=1)

    chat = f"""微信群聊导出记录：《梧桐里{p['address'].split()[-2]}合租小分队》
导出时间：2026-12-31 22:15

[2026-01-12 20:18] {rm2}：我翻相册找到之前拍的公告栏水电价，存成 旧电价截图.txt 丢共享文件夹了，一档好像是 {ot['e_t1']} 度，峰电 {_fmt_yuan(ot['r_p1'])}，挺便宜的。
[2026-01-12 20:26] {rm1}：不对不对，那是 2024 年的旧标准！物业上个月底发了正式文件，2026 年 1 月 1 日起涨了一点、档位也变了，我刚把《电价通知_2026.txt》也放进文件夹了，今年统一按 2026 版算，旧截图别用了。
[2026-01-12 20:29] {rm2}：哦哦好的，那旧图放着也没删，年底结算记得看 2026 那个。

[2026-06-12 19:42] {rep_payer}：家人们，今天 {rep['item']} 我先给师傅转了 {_fmt_yuan(rep['cents'])} 元，先记在账本里了，回头跟房东沟通看谁出。
[2026-06-13 10:15] {rm1}：我问房东了，合同写了房屋自带设施自然老化维修归房东，他让把发票发他。
[2026-06-15 14:30] {rep_payer}：收到了！房东刚刚单独微信转我 {_fmt_yuan(rep['cents'])} 元把那笔维修费报销结清了！
[2026-06-15 14:33] {rm1}：太好了！那账本里 6 月 12 号那笔 {_fmt_yuan(rep['cents'])} 元维修费就已经结清了，年底结算水电的时候**不要算作 {rep_payer} 的已预付，也不用大家分摊**哈。
[2026-06-15 14:35] {rep_payer}：明白，收到！

{mid_chat}

[{trip_chat_date.isoformat()} 20:40] {rm4}：我刚从{tr['city']}出差回来！从 {tr['start'].isoformat()} 到 {tr['end'].isoformat()} 整整 {tr['days']} 天人都不在家，一口水没喝、一度电没开，10 月份我在家连半个月都不到（只待了 {31 - tr['days']} 天）。年底算账的时候，这 {tr['days']} 天的水电和 10 月网费能不能给我扣掉啊？我大概算了下，扣掉我还能省好几十块呢。
[{trip_chat_date.isoformat()} 20:48] {rm3}：啊这……咱们年初签《合租约定.md》第二条不是白纸黑字写了“短期出差、旅游、探亲未退租不扣减在住天数”吗？我端午中秋也回老家好几天，也没扣过呀。
[{trip_chat_date.isoformat()} 20:52] {rm1}：嗯，确实是当初四个人签字定好的，房间空着东西都在、没办退租就照常算在住天数，不然每个人出差回家都要来回扣太扯皮了。还是统一按《合租约定.md》执行吧。
[{trip_chat_date.isoformat()} 21:03] {rm4}：行吧行吧，翻了下当初签的约定确实这么写的，是我忘了。那按约定来，出差这 {tr['days']} 天不扣，水电和 10 月网费我照常摊！

[2026-12-31 21:10] {rm4}：我刚才拿计算器粗算了一下咱们今年电费，看了眼每次抄表也就七八百度，连一档 {t['e_t1']} 度的一半都不到，今年咱们肯定没触发阶梯加价，全按一档算就行了吧！
[2026-12-31 21:16] {rm1}：醒醒老兄，电价通知写的是**年度累计阶梯**！咱们全年加起来都快五千度了，早就进三档了！而且水费也是年度累计阶梯。别自己拍脑袋算了，我把全部文件整理好发给靠谱的人帮咱们精确算一遍，出个 `结算.csv` 大家照着转钱。
"""
    write(workdir / "微信记录.txt", chat)
