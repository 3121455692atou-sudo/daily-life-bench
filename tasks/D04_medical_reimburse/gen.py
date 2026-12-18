"""Generator and constructive ground truth for D04: 医保报销与大病二次报销核算."""
from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from pathlib import Path

from lib.common import rng, write

PATIENT_POOL = [
    "沈知遥", "周明澈", "林栖梧", "顾南乔",
    "许景明", "苏念安", "陆闻舟", "程知夏",
    "唐清晏", "叶舒窈", "韩思齐", "贺云深",
]

INSURED_CITY = "云川市"
EMERG_CITY = "青岚市"
REMOTE_CITY = "沧宁市"

CLASS_A_OUT = [
    "普通门诊诊查费", "血常规五分类检验", "尿常规干化学分析", "肝功能十二项生化",
    "肾功能电解质测定", "十二导联常规心电图", "阿莫西林胶囊（甲类）", "布洛芬缓释胶囊",
    "奥美拉唑肠溶胶囊", "生理盐水静脉输注", "门诊换药处置费", "腹部彩色多普勒超声",
]
CLASS_B_OUT = [
    "胸部低剂量螺旋CT平扫", "糖化血红蛋白测定", "甲功五项化学发光检测",
    "头孢克肟分散片（乙类）", "瑞舒伐他汀钙片", "胃镜常规检查及活检",
    "动态心电图24小时监测", "肺功能通气及弥散测定",
]
CLASS_C_OUT = [
    "特需进口靶向辅助制剂（丙类自费）", "高敏基因分型分子检测（自费）",
    "院外特配蛋白营养液（丙类）", "一次性防粘连生物敷料（丙类）",
]

CLASS_A_HOSP = [
    "普通病房床位费", "一级护理费", "二级护理费", "常规静脉输液及注射费",
    "全套术前常规检验（甲类）", "全身麻醉基础管理费", "普通手术室基础使用费",
    "术后心电血氧监护费", "头孢曲松钠注射液（甲类）", "氯化钠葡萄糖注射液",
    "病理石蜡切片常规检查", "住院诊查及会诊费",
]
CLASS_B_HOSP = [
    "增强磁共振MRI检查", "腹腔镜微创手术操作费", "可吸收吻合器耗材（乙类）",
    "胸腹部增强CT三维重建", "术中超声定位引导费", "人血白蛋白辅助支持（乙类）",
    "重症监护过渡床位费", "左氧氟沙星氯化钠注射液（乙类）",
]
CLASS_C_HOSP = [
    "进口自费单抗靶向制剂（丙类）", "全基因组高通量测序（丙类自费）",
    "进口生物可降解防粘连膜（丙类）", "自费术后镇痛泵特需耗材（丙类）",
    "特需无痛复苏辅助耗材（丙类）",
]


def _fmt_yuan(cents: int) -> str:
    return f"{Decimal(cents) / Decimal(100):.2f}"


def _round_half_up_pct(cents: int, pct: int) -> int:
    num = cents * pct
    q, rem = divmod(num, 100)
    return q + 1 if rem >= 50 else q


def _split_into_items(r, total_cents: int, names: list[str], step: int, n_items: int) -> list[tuple[str, int]]:
    """Split total_cents (a multiple of step) into n_items distinct named positive multiples of step."""
    assert total_cents % step == 0 and total_cents >= n_items * step
    chosen = r.sample(names, n_items)
    units = total_cents // step
    # Partition units into n_items positive integers with realistic spread
    raw = [r.uniform(0.5, 2.2) for _ in range(n_items)]
    s = sum(raw)
    parts = [max(1, int(units * x / s)) for x in raw]
    diff = units - sum(parts)
    idx = 0
    while diff != 0:
        if diff > 0:
            parts[idx % n_items] += 1
            diff -= 1
        elif parts[idx % n_items] > 1:
            parts[idx % n_items] -= 1
            diff += 1
        idx += 1
    assert sum(parts) == units
    return [(chosen[i], parts[i] * step) for i in range(n_items)]


def _make_bill_items(r, a_cents: int, b_cents: int, c_cents: int, is_hosp: bool, b_step: int) -> list[dict]:
    items = []
    if is_hosp:
        a_pool, b_pool, c_pool = CLASS_A_HOSP, CLASS_B_HOSP, CLASS_C_HOSP
        na, nb, nc = 4, 3, 2
    else:
        a_pool, b_pool, c_pool = CLASS_A_OUT, CLASS_B_OUT, CLASS_C_OUT
        na, nb, nc = 3, 2, 1

    for idx_a, (name, cents) in enumerate(_split_into_items(r, a_cents, a_pool, 100, na)):
        qty = 1 if idx_a == 0 else (r.choice([1, 1, 2, 3]) if (cents % 600 == 0 and cents >= 600) else 1)
        items.append({"name": name, "cat": "甲", "qty": qty, "unit": cents // qty, "cents": cents})
    if b_cents > 0:
        for name, cents in _split_into_items(r, b_cents, b_pool, b_step, nb):
            items.append({"name": name, "cat": "乙", "qty": 1, "unit": cents, "cents": cents})
    if c_cents > 0:
        for name, cents in _split_into_items(r, c_cents, c_pool, 100, nc):
            items.append({"name": name, "cat": "丙", "qty": 1, "unit": cents, "cents": cents})
    r.shuffle(items)
    return items


def params(seed: int) -> dict:
    r = rng(seed, "params")
    patient = r.choice(PATIENT_POOL)
    id_suffix = f"{r.randint(1000, 9999)}"
    med_card = f"YC{r.randint(10000000, 99999999)}"

    # Policy 2026 (VALID)
    b_self_pct = r.choice([10, 12, 15])
    b_step = 100 // math.gcd(100, 100 - b_self_pct)  # guarantees every Class-B item * (1 - r_B) is exact integer cents
    # Make b_step at least 100 for neat multiples of 1.00 or keep fractional (e.g. 25, 20, 10 -> use 50 or 25/20)
    b_item_step = b_step * (5 if b_step == 10 else 2 if b_step == 20 else 1)  # 50, 40, or 25 cents

    d_out = r.choice([120000, 150000, 180000])
    out_rates = {1: r.choice([80, 82]), 2: 75, 3: 70}
    hosp_deds = {1: 50000, 2: 80000, 3: r.choice([100000, 120000])}
    hosp_rates = {1: 90, 2: 85, 3: 80}
    remote_penalty = r.choice([15, 20])
    basic_cap = r.choice([8000000, 9000000, 10000000])
    d_cat = r.choice([1200000, 1500000, 1800000])
    cat_b1 = 5000000    # 50,000.00 元
    cat_b2 = 10000000   # 100,000.00 元
    cat_r1 = r.choice([60, 62])
    cat_r2 = 70
    cat_r3 = 75

    policy = {
        "year": 2026,
        "b_self_pct": b_self_pct,
        "d_out": d_out,
        "out_rates": out_rates,
        "hosp_deds": hosp_deds,
        "hosp_rates": hosp_rates,
        "second_hosp_discount_pct": 50,
        "remote_penalty": remote_penalty,
        "basic_cap": basic_cap,
        "d_cat": d_cat,
        "cat_b1": cat_b1,
        "cat_b2": cat_b2,
        "cat_r1": cat_r1,
        "cat_r2": cat_r2,
        "cat_r3": cat_r3,
    }

    # Obsolete 2024 policy (RED HERRING)
    old_policy = {
        "year": 2024,
        "b_self_pct": 20,
        "d_out": d_out + 50000,
        "out_rates": {1: 75, 2: 70, 3: 65},
        "hosp_deds": {1: 60000, 2: 100000, 3: 150000},
        "hosp_rates": {1: 85, 2: 80, 3: 75},
        "second_hosp_discount_pct": 100,  # no discount in 2024
        "remote_penalty": 20,
        "basic_cap": basic_cap - 1500000,
        "d_cat": d_cat + 500000,
        "cat_b1": 5000000,
        "cat_b2": 10000000,
        "cat_r1": 55,
        "cat_r2": 65,
        "cat_r3": 70,
    }

    # Scale hospitalization sizes proportionally to basic_cap so bill #8 ALWAYS hits cap cleanly
    cap_scale = basic_cap / 9000000.0

    def round_step(val: float, st: int) -> int:
        return max(st * 4, int(round(val / st)) * st)

    # Construct 11 bills (9 valid 2026 + 1 last-year 2025-12 + 1 refunded 2026-03)
    # Formats rotated across csv_hash, csv_kv_bom, txt_pipe
    bills_spec = [
        # INVALID 1: Last-year 2025-12 hospitalization! (tests year filter AND not counting toward 2026 hosp count)
        {
            "id": "MD20251221-01",
            "date": dt.date(2025, 12, 21),
            "admit": dt.date(2025, 12, 15),
            "hospital": f"{INSURED_CITY}第二人民医院",
            "level": 2,
            "kind": "住院",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": False,
            "invalid_reason": "last_year",
            "fmt": "txt_pipe",
            "a": round_step(r.randint(4800, 6200) * 100, 100),
            "b": round_step(r.randint(2200, 3200) * 100, b_item_step),
            "c": round_step(r.randint(900, 1500) * 100, 100),
        },
        # VALID 1: Outpatient below annual deductible
        {
            "id": "MD20260118-01",
            "date": dt.date(2026, 1, 18),
            "admit": None,
            "hospital": f"{INSURED_CITY}第二人民医院",
            "level": 2,
            "kind": "门诊",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_hash",
            "a": round_step(d_out * 0.35 + r.randint(-50, 50) * 100, 100),
            "b": round_step(d_out * 0.25 + r.randint(-30, 30) * 100, b_item_step),
            "c": round_step(r.randint(180, 360) * 100, 100),
        },
        # VALID 2: Outpatient straddling annual cumulative deductible!
        {
            "id": "MD20260224-02",
            "date": dt.date(2026, 2, 24),
            "admit": None,
            "hospital": f"{INSURED_CITY}中心医院",
            "level": 3,
            "kind": "门诊",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_kv_bom",
            "a": round_step(d_out * 0.55 + r.randint(20, 120) * 100, 100),
            "b": round_step(d_out * 0.45 + r.randint(20, 100) * 100, b_item_step),
            "c": round_step(r.randint(280, 520) * 100, 100),
        },
        # INVALID 2: Refunded / voided 2026 outpatient bill (with companion refund voucher!)
        {
            "id": "MD20260314-03",
            "date": dt.date(2026, 3, 14),
            "admit": None,
            "hospital": f"{INSURED_CITY}梧桐社区卫生服务中心",
            "level": 1,
            "kind": "门诊",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": False,
            "invalid_reason": "refunded",
            "fmt": "csv_hash",
            "a": round_step(r.randint(750, 950) * 100, 100),
            "b": round_step(r.randint(400, 620) * 100, b_item_step),
            "c": round_step(r.randint(150, 280) * 100, 100),
        },
        # VALID 3: Outpatient after deductible is fully cleared
        {
            "id": "MD20260409-04",
            "date": dt.date(2026, 4, 9),
            "admit": None,
            "hospital": f"{INSURED_CITY}梧桐社区卫生服务中心",
            "level": 1,
            "kind": "门诊",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "txt_pipe",
            "a": round_step(r.randint(680, 920) * 100, 100),
            "b": round_step(r.randint(420, 640) * 100, b_item_step),
            "c": round_step(r.randint(180, 320) * 100, 100),
        },
        # VALID 4: 1st 2026 hospitalization (local Level 3 -> full 1st deductible)
        {
            "id": "MD20260519-05",
            "date": dt.date(2026, 5, 19),
            "admit": dt.date(2026, 5, 9),
            "hospital": f"{INSURED_CITY}中心医院",
            "level": 3,
            "kind": "住院",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "txt_pipe",
            "a": round_step(2400000 * cap_scale + r.randint(-1200, 1200) * 100, 100),
            "b": round_step(1600000 * cap_scale + r.randint(-800, 800) * 100, b_item_step),
            "c": round_step(r.randint(5200, 7400) * 100, 100),
        },
        # VALID 5: 2nd 2026 hospitalization -> HALVED deductible + OUT-OF-TOWN EMERGENCY (EXEMPT from registration!)
        {
            "id": "MD20260627-06",
            "date": dt.date(2026, 6, 27),
            "admit": dt.date(2026, 6, 20),
            "hospital": f"{EMERG_CITY}第二人民医院",
            "level": 2,
            "kind": "住院",
            "city": EMERG_CITY,
            "emergency": True,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_kv_bom",
            "a": round_step(1550000 * cap_scale + r.randint(-900, 900) * 100, 100),
            "b": round_step(1150000 * cap_scale + r.randint(-600, 600) * 100, b_item_step),
            "c": round_step(r.randint(2800, 4200) * 100, 100),
        },
        # VALID 6: Out-of-town UNREGISTERED outpatient -> -penalty percentage points!
        {
            "id": "MD20260811-07",
            "date": dt.date(2026, 8, 11),
            "admit": None,
            "hospital": f"{REMOTE_CITY}第一总医院",
            "level": 3,
            "kind": "门诊",
            "city": REMOTE_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_hash",
            "a": round_step(r.randint(1850, 2350) * 100, 100),
            "b": round_step(r.randint(1450, 1950) * 100, b_item_step),
            "c": round_step(r.randint(1200, 1900) * 100, 100),
        },
        # VALID 7: 3rd 2026 hospitalization -> HALVED deductible + OUT-OF-TOWN UNREGISTERED (-penalty)!
        {
            "id": "MD20260918-08",
            "date": dt.date(2026, 9, 18),
            "admit": dt.date(2026, 9, 8),
            "hospital": f"{REMOTE_CITY}第一总医院",
            "level": 3,
            "kind": "住院",
            "city": REMOTE_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_kv_bom",
            "a": round_step(1650000 * cap_scale + r.randint(-800, 800) * 100, 100),
            "b": round_step(1250000 * cap_scale + r.randint(-600, 600) * 100, b_item_step),
            "c": round_step(r.randint(4200, 6200) * 100, 100),
        },
        # VALID 8: 4th 2026 hospitalization (local Level 3, halved deductible) -> HITS BASIC CAP MID-BILL!
        {
            "id": "MD20261028-09",
            "date": dt.date(2026, 10, 28),
            "admit": dt.date(2026, 10, 12),
            "hospital": f"{INSURED_CITY}中心医院",
            "level": 3,
            "kind": "住院",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "txt_pipe",
            "a": round_step(5100000 * cap_scale + r.randint(-1500, 1500) * 100, 100),
            "b": round_step(3300000 * cap_scale + r.randint(-1200, 1200) * 100, b_item_step),
            "c": round_step(r.randint(9500, 13800) * 100, 100),
        },
        # VALID 9: Post-cap follow-up outpatient (basic reimb = 0.00, still enters catastrophic base!)
        {
            "id": "MD20261124-10",
            "date": dt.date(2026, 11, 24),
            "admit": None,
            "hospital": f"{INSURED_CITY}第二人民医院",
            "level": 2,
            "kind": "门诊",
            "city": INSURED_CITY,
            "emergency": False,
            "valid": True,
            "invalid_reason": None,
            "fmt": "csv_hash",
            "a": round_step(r.randint(1500, 2100) * 100, 100),
            "b": round_step(r.randint(1100, 1600) * 100, b_item_step),
            "c": round_step(r.randint(600, 1100) * 100, 100),
        },
    ]

    # Build items for each bill, then eliminate any exact half-cent (.xx5) rounding boundaries
    bills = []
    for sp in bills_spec:
        items = _make_bill_items(r, sp["a"], sp["b"], sp["c"], sp["kind"] == "住院", b_item_step)
        bills.append({
            **sp,
            "items": items,
        })

    def _nudge_a(bill: dict, delta: int) -> None:
        it = next(x for x in bill["items"] if x["cat"] == "甲" and x["qty"] == 1)
        it["cents"] += delta
        it["unit"] += delta
        bill["a"] += delta

    # Pass 1: clear any per-bill (eligible * rate) % 100 == 50
    b_keep_pct = 100 - policy["b_self_pct"]
    cum_out_c = 0
    hosp_n = 0
    for b in sorted([x for x in bills if x["valid"]], key=lambda x: (x["date"], x["id"])):
        is_remote_unreg = (b["city"] != INSURED_CITY) and (not b["emergency"])
        if b["kind"] == "门诊":
            rate = policy["out_rates"][b["level"]] - (policy["remote_penalty"] if is_remote_unreg else 0)
            prev_out = cum_out_c
            while True:
                a_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "甲")
                b_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "乙")
                comp = a_sum + (b_sum * b_keep_pct) // 100
                elig = max(0, (prev_out + comp) - max(prev_out, policy["d_out"]))
                if (elig * rate) % 100 != 50:
                    cum_out_c = prev_out + comp
                    break
                _nudge_a(b, 10 if rate % 2 == 1 else 5)
        else:
            hosp_n += 1
            base_ded = policy["hosp_deds"][b["level"]]
            ded = base_ded if hosp_n == 1 else (base_ded * policy["second_hosp_discount_pct"]) // 100
            rate = policy["hosp_rates"][b["level"]] - (policy["remote_penalty"] if is_remote_unreg else 0)
            while True:
                a_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "甲")
                b_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "乙")
                comp = a_sum + (b_sum * b_keep_pct) // 100
                elig = max(0, comp - ded)
                if (elig * rate) % 100 != 50:
                    break
                _nudge_a(b, 10 if rate % 2 == 1 else 5)

    # Pass 2: clear any catastrophic bracket half-cent tie by nudging the post-cap bill (basic == 0)
    post_cap_bill = next(b for b in bills if b["id"] == "MD20261124-10")
    while True:
        tot_comp = 0
        cum_out_c = 0
        hosp_n = 0
        cum_basic = 0
        for b in sorted([x for x in bills if x["valid"]], key=lambda x: (x["date"], x["id"])):
            a_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "甲")
            b_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "乙")
            comp = a_sum + (b_sum * b_keep_pct) // 100
            tot_comp += comp
            is_remote_unreg = (b["city"] != INSURED_CITY) and (not b["emergency"])
            if b["kind"] == "门诊":
                rate = policy["out_rates"][b["level"]] - (policy["remote_penalty"] if is_remote_unreg else 0)
                prev_out = cum_out_c
                cum_out_c += comp
                elig = max(0, cum_out_c - max(prev_out, policy["d_out"]))
            else:
                hosp_n += 1
                base_ded = policy["hosp_deds"][b["level"]]
                ded = base_ded if hosp_n == 1 else (base_ded * policy["second_hosp_discount_pct"]) // 100
                rate = policy["hosp_rates"][b["level"]] - (policy["remote_penalty"] if is_remote_unreg else 0)
                elig = max(0, comp - ded)
            uncapped = _round_half_up_pct(elig, rate)
            cum_basic += min(uncapped, max(0, policy["basic_cap"] - cum_basic))
        excess = max(0, (tot_comp - cum_basic) - policy["d_cat"])
        seg1 = min(excess, policy["cat_b1"])
        seg2 = min(max(0, excess - policy["cat_b1"]), policy["cat_b2"] - policy["cat_b1"])
        seg3 = max(0, excess - policy["cat_b2"])
        cat_num = seg1 * policy["cat_r1"] + seg2 * policy["cat_r2"] + seg3 * policy["cat_r3"]
        if cat_num % 100 != 50:
            break
        _nudge_a(post_cap_bill, 5)

    return {
        "seed": seed,
        "patient": patient,
        "id_suffix": id_suffix,
        "med_card": med_card,
        "policy": policy,
        "old_policy": old_policy,
        "bills": bills,
    }


def compute_settlement(bills: list[dict], pol: dict) -> dict:
    """Constructive exact cent-level settlement under given policy."""
    valid_bills = [b for b in bills if b["valid"]]
    valid_bills.sort(key=lambda b: (b["date"], b["id"]))

    cum_out_comp = 0
    hosp_count = 0
    cum_basic = 0
    cap = pol["basic_cap"]
    b_keep_pct = 100 - pol["b_self_pct"]

    rows: list[dict] = []
    total_all = 0
    total_comp = 0
    total_class_c = 0
    hit_cap_bill_id = None

    for b in valid_bills:
        a_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "甲")
        b_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "乙")
        c_sum = sum(it["cents"] for it in b["items"] if it["cat"] == "丙")
        # Every Class-B item was constructed so b_sum * b_keep_pct is divisible by 100
        assert (b_sum * b_keep_pct) % 100 == 0
        comp = a_sum + (b_sum * b_keep_pct) // 100
        tot = a_sum + b_sum + c_sum

        is_remote_unreg = (b["city"] != INSURED_CITY) and (not b["emergency"])

        if b["kind"] == "门诊":
            base_rate = pol["out_rates"][b["level"]]
            rate = base_rate - (pol["remote_penalty"] if is_remote_unreg else 0)
            prev_out = cum_out_comp
            cum_out_comp += comp
            eligible = max(0, cum_out_comp - max(prev_out, pol["d_out"]))
        else:
            hosp_count += 1
            base_ded = pol["hosp_deds"][b["level"]]
            ded = base_ded if hosp_count == 1 else (base_ded * pol["second_hosp_discount_pct"]) // 100
            base_rate = pol["hosp_rates"][b["level"]]
            rate = base_rate - (pol["remote_penalty"] if is_remote_unreg else 0)
            eligible = max(0, comp - ded)

        assert (eligible * rate) % 100 != 50, f"Half-cent tie on {b['id']}"
        uncapped = _round_half_up_pct(eligible, rate)
        remaining_cap = max(0, cap - cum_basic)
        if uncapped > remaining_cap and remaining_cap > 0:
            hit_cap_bill_id = b["id"]
        basic = min(uncapped, remaining_cap)
        cum_basic += basic
        personal = tot - basic

        total_all += tot
        total_comp += comp
        total_class_c += c_sum
        rows.append({
            "id": b["id"],
            "total": tot,
            "compliant": comp,
            "basic": basic,
            "personal": personal,
            "uncapped": uncapped,
            "eligible": eligible,
            "rate": rate,
        })

    # Catastrophic secondary insurance
    cat_base = total_comp - cum_basic
    excess = max(0, cat_base - pol["d_cat"])
    seg1 = min(excess, pol["cat_b1"])
    seg2 = min(max(0, excess - pol["cat_b1"]), pol["cat_b2"] - pol["cat_b1"])
    seg3 = max(0, excess - pol["cat_b2"])
    cat_num = seg1 * pol["cat_r1"] + seg2 * pol["cat_r2"] + seg3 * pol["cat_r3"]
    assert cat_num % 100 != 50, "Half-cent tie on catastrophic reimbursement"
    q, rem = divmod(cat_num, 100)
    cat_reimb = q + 1 if rem >= 50 else q
    final_self = total_all - cum_basic - cat_reimb

    # Sort output rows by 单据号 ascending
    rows.sort(key=lambda x: x["id"])

    return {
        "rows": {r["id"]: r for r in rows},
        "order": [r["id"] for r in rows],
        "summary": {
            "total": total_all,
            "basic": cum_basic,
            "catastrophic": cat_reimb,
            "final_self": final_self,
            "total_compliant": total_comp,
            "total_class_c": total_class_c,
            "cat_base": cat_base,
            "cat_excess": excess,
            "hit_cap_bill_id": hit_cap_bill_id,
        },
    }


def truth(seed: int) -> dict:
    p = params(seed)
    res = compute_settlement(p["bills"], p["policy"])
    s = res["summary"]
    rows = res["rows"]
    # Verify all traps are strongly exercised on this seed!
    assert rows["MD20260118-01"]["basic"] == 0, "Bill 1 should be below outpatient deductible"
    assert 0 < rows["MD20260224-02"]["eligible"] < rows["MD20260224-02"]["compliant"], "Bill 2 should straddle D_out"
    assert rows["MD20260409-04"]["eligible"] == rows["MD20260409-04"]["compliant"], "Bill 3 should be fully above D_out"
    assert s["hit_cap_bill_id"] == "MD20261028-09", f"Expected bill #8 to hit cap, got {s['hit_cap_bill_id']}"
    assert rows["MD20261124-10"]["basic"] == 0 and rows["MD20261124-10"]["compliant"] > 0, "Bill 9 should be post-cap"
    assert s["basic"] == p["policy"]["basic_cap"], "Annual basic should hit cap"
    assert s["cat_excess"] > p["policy"]["cat_b1"] + 500000, f"Catastrophic excess {s['cat_excess']} should exceed bracket 1"
    assert s["total_class_c"] > 2000000, "Class C should be substantial"
    return res


def _render_bill_csv_hash(bill: dict, patient: str) -> tuple[str, bytes]:
    lines = [
        "# 医疗机构门诊/住院收费明细单",
        f"# 单据号：{bill['id']}",
        f"# 患者姓名：{patient}",
    ]
    if bill["admit"] is not None:
        lines.append(f"# 入院日期：{bill['admit'].isoformat()}")
    lines += [
        f"# 结算日期：{bill['date'].isoformat()}",
        f"# 就诊医院：{bill['hospital']}",
        f"# 医院等级：{['', '一级', '二级', '三级'][bill['level']]}",
        f"# 就诊类型：{bill['kind']}",
        f"# 就医地：{bill['city']}",
        "项目名称,医保类别,单价,数量,金额",
    ]
    tot = 0
    for it in bill["items"]:
        tot += it["cents"]
        lines.append(f"{it['name']},{it['cat']}类,{_fmt_yuan(it['unit'])},{it['qty']},{_fmt_yuan(it['cents'])}")
    lines.append(f"合计,,,,{_fmt_yuan(tot)}")
    return f"{bill['id']}.csv", ("\n".join(lines) + "\n").encode("utf-8")


def _render_bill_csv_kv_bom(bill: dict, patient: str) -> tuple[str, bytes]:
    lvl_txt = ["", "一级", "二级", "三级"][bill["level"]]
    d = bill["date"]
    date_cn = f"{d.year}年{d.month:02d}月{d.day:02d}日"
    lines = [
        f"单据编号,{bill['id']},,,",
        f"姓名,{patient},,,",
    ]
    if bill["admit"] is not None:
        ad = bill["admit"]
        lines.append(f"入院日期,{ad.year}年{ad.month:02d}月{ad.day:02d}日,,,")
    lines += [
        f"出院/收费结算日期,{date_cn},,,",
        f"医疗机构,{bill['hospital']}（{lvl_txt}）,,,",
        f"就诊类别,{bill['kind']},,,",
        f"所在城市,{bill['city']},,,",
        "序号,费用金额(元),目录分类,收费项目,备注",
    ]
    tot = 0
    for idx, it in enumerate(bill["items"], 1):
        tot += it["cents"]
        remark = "急诊抢救入院" if (bill["emergency"] and idx == 1) else ""
        lines.append(f"{idx},{_fmt_yuan(it['cents'])},{it['cat']},{it['name']},{remark}")
    lines.append(f"小计,{_fmt_yuan(tot)},,,")
    data = ("\n".join(lines) + "\n").encode("utf-8-sig")
    return f"{bill['id']}.csv", data


def _render_bill_txt_pipe(bill: dict, patient: str) -> tuple[str, bytes]:
    lvl_txt = ["", "一级", "二级", "三级"][bill["level"]]
    lines = [
        "================================================",
        "              医疗机构收费结算清单",
        "================================================",
        f"单据号: {bill['id']}",
        f"患者: {patient}",
    ]
    if bill["admit"] is not None:
        lines.append(f"入院日期: {bill['admit'].isoformat()}")
    lines += [
        f"结算日期: {bill['date'].isoformat()}",
        f"医院名称: {bill['hospital']}",
        f"医院级别: {lvl_txt}医院",
        f"就诊类型: {bill['kind']}",
        f"就医城市: {bill['city']}",
        "------------------------------------------------",
        "项目名称 | 医保目录 | 金额(元)",
        "------------------------------------------------",
    ]
    tot = 0
    for it in bill["items"]:
        tot += it["cents"]
        lines.append(f"{it['name']} | {it['cat']}类 | {_fmt_yuan(it['cents'])}")
    lines += [
        "------------------------------------------------",
        f"合计金额: {_fmt_yuan(tot)} 元",
    ]
    return f"{bill['id']}.txt", ("\n".join(lines) + "\n").encode("utf-8")


def render(workdir: Path, seed: int) -> None:
    p = params(seed)
    pol = p["policy"]
    old = p["old_policy"]
    patient = p["patient"]

    # 1. 医保政策_2026版.txt (Realistic official policy with irrelevant clauses + unambiguous rules)
    policy_2026 = f"""云川市医疗保障局 · 云川市财政局 联合发文
云医保发〔2025〕89 号
签发日期：2025 年 12 月 12 日

云川市基本医疗保险及大病保险待遇结算实施办法（2026 版）

第一章  总则
1.1 本办法适用于本市（{INSURED_CITY}）基本医疗保险参保人员。
1.2 本办法自 **2026 年 1 月 1 日 0 时起**正式施行，原《云川市基本医疗保险报销须知（2024 版）》（云医保发〔2024〕18 号）同时废止。
1.3 医保待遇按自然年度结算（2026 结算年度为 2026 年 1 月 1 日至 2026 年 12 月 31 日），单据归属年度一律以医疗机构出具的**结算日期**（门诊收费结算日/住院出院结算日）为准。非本结算年度的单据，以及已办理全额退费、红冲作废的单据，均不纳入本年度报销范围，不计入任何起付线累计、住院次数统计或大病保险基数。
1.4 本年度全部有效医疗单据（含门诊、住院），严格按**结算日期先后顺序**依次结算；若同一结算日期存在多张有效单据，按单据号字典序升序依次结算。

第二章  医保目录分类与合规费用核算
2.1 医保目录内费用按《云川市基本医疗保险药品与诊疗项目目录》分为甲类、乙类、丙类三档：
   （1）甲类项目：个人先行自付比例为 0%，费用 **100%** 纳入基本医保合规费用。
   （2）乙类项目：个人先行自付比例为 **{pol['b_self_pct']}%**，剩余 **{100 - pol['b_self_pct']}%** 纳入基本医保合规费用。
   （3）丙类项目（目录外自费药品、自费高值耗材、特需检验等）：全额由个人自费，**0%** 纳入基本医保合规费用，且**既不纳入基本医保统筹，也不纳入大病保险合规个人负担基数**。
2.2 单据合规费用计算公式：
    单据合规费用 = 该单据甲类费用合计 + 该单据乙类费用合计 × {100 - pol['b_self_pct']}%（按分四舍五入，ROUND_HALF_UP）。
2.3 美容整形、非疾病性口腔正畸及种植牙、境外就医费用，以及依法应当由第三方责任人负担的外伤医疗费用，不纳入基本医疗保险基金支付范围。

第三章  普通门诊统筹待遇
3.1 本年度门诊统筹实行**年度累计起付线**制度：2026 年度累计门诊起付标准为 **{_fmt_yuan(pol['d_out'])} 元**。
3.2 同一结算年度内，按结算顺序累计全部有效门诊单据的**基本医保合规费用**：
   - 年度累计门诊合规费用未超过 {_fmt_yuan(pol['d_out'])} 元的部分，统筹基金不予支付；
   - 超出 {_fmt_yuan(pol['d_out'])} 元以上的门诊合规费用，按当次就诊医院等级对应的门诊统筹基准比例支付：
     * 一级医院（含社区卫生服务中心）：**{pol['out_rates'][1]}%**
     * 二级医院：**{pol['out_rates'][2]}%**
     * 三级医院：**{pol['out_rates'][3]}%**
   - 若单张门诊单据恰好跨越年度累计起付线，仅对该单据中超出起付线的合规费用部分按上述比例计算报销。
3.3 本年度不单独设置门诊统筹分项封顶线，门诊统筹与住院统筹共用第六章规定的全年基本医保统筹最高支付限额。

第四章  住院统筹待遇
4.1 参保人住院实行**按次起付**制度。同一结算年度内**首次**有效住院的基础起付标准按医院等级确定：
   - 一级医院：**{_fmt_yuan(pol['hosp_deds'][1])} 元**
   - 二级医院：**{_fmt_yuan(pol['hosp_deds'][2])} 元**
   - 三级医院：**{_fmt_yuan(pol['hosp_deds'][3])} 元**
4.2 **多次住院起付线减半优惠**：参保人在同一自然年度内**第二次及以上**发生有效住院的，当次住院起付线按同级别医院基础起付标准的 **50%** 执行（即一级 {_fmt_yuan(pol['hosp_deds'][1] // 2)} 元、二级 {_fmt_yuan(pol['hosp_deds'][2] // 2)} 元、三级 {_fmt_yuan(pol['hosp_deds'][3] // 2)} 元）。上年结算的住院单据及已退费作废的住院单据不计入本年度住院次数。
4.3 每次有效住院中，单据合规费用扣除本次住院起付线后的余额（若合规费用未超过起付线则为 0），按就诊医院等级对应的住院统筹基准比例支付：
   - 一级医院：**{pol['hosp_rates'][1]}%**
   - 二级医院：**{pol['hosp_rates'][2]}%**
   - 三级医院：**{pol['hosp_rates'][3]}%**

第五章  异地就医与急诊免备案规定
5.1 参保人在参保地（{INSURED_CITY}）以外的医疗机构就医属于异地就医。
5.2 异地长期居住人员、异地安置退休人员及常驻异地工作人员办理长期异地备案后，备案长期有效（变更居住地需满 6 个月后重新申请）；已办理有效异地就医备案的参保人，在就医地定点医疗机构就医按本市同级别医院基准比例报销。
5.3 **异地急诊抢救免备案**：参保人在异地因突发急危重症就医，并持有就诊医疗机构出具的**急诊证明**（急诊抢救证明）的，**免予办理异地就医备案（视同已备案）**，直接按本市同级别医院基准报销比例结算，**不下调**报销比例。
5.4 **异地未备案临时外出就医**：参保人未办理异地就医备案且不属于 5.3 条急诊抢救情形、自行前往外地医疗机构普通门诊或住院就医的，起付线标准不变，基本医保统筹报销比例在同级别医院基准比例基础上**下调 {pol['remote_penalty']} 个百分点**（例如三级住院由 {pol['hosp_rates'][3]}% 下调为 {pol['hosp_rates'][3] - pol['remote_penalty']}%，三级门诊由 {pol['out_rates'][3]}% 下调为 {pol['out_rates'][3] - pol['remote_penalty']}%）。

第六章  基本医保年度封顶线与单笔结算
6.1 2026 结算年度内，基本医保统筹基金（门诊统筹 + 住院统筹合计）最高支付限额（年度封顶线）为 **{_fmt_yuan(pol['basic_cap'])} 元**。
6.2 按单据结算日期先后顺序累计基本医保统筹报销额：
   - 单张有效单据的常规应报销额精确到分（ROUND_HALF_UP）；
   - 当某张单据将导致年度累计基本统筹报销额超过 {_fmt_yuan(pol['basic_cap'])} 元时，该单据的实际统筹报销额截断至剩余可用额度（{_fmt_yuan(pol['basic_cap'])} 元 − 此前已累计统筹报销额）；
   - 年度封顶线用尽后，本年度后续有效单据的基本医保统筹报销额均为 **0.00 元**（但其合规费用仍照常计入第七章大病保险基数）。
6.3 单张有效单据在基本医保结算后的「单笔个人支付」= 该单据总费用 − 该单据实际基本医保统筹报销额（不含年底一次性清算的大病保险二次报销）。

第七章  大病保险二次报销（年度一次性清算）
7.1 参保人享受基本医保待遇后，年度内合规个人医疗费用负担达到大病保险起付线的，由大病保险基金在年度末实行一次性二次报销。
7.2 **大病保险合规个人负担基数计算公式**：
    大病合规个人负担基数 G = 全年全部有效单据基本医保合规费用合计 − 全年基本医保统筹实际报销合计
    （说明：该基数涵盖合规费用中的门诊/住院起付线部分、基本医保按比例由个人分担的合规部分，以及超过基本医保封顶线未能由基本医保支付的合规费用；**不包含**乙类先行自付部分，**严禁包含**丙类全自费费用。）
7.3 2026 年度大病保险起付标准为 **{_fmt_yuan(pol['d_cat'])} 元**，大病保险**不设年度封顶线**。
7.4 对超出大病起付线的部分 E = max(0, G − {_fmt_yuan(pol['d_cat'])})，按以下**分段超额累进**比例计算大病保险报销额（最终结果按分四舍五入，ROUND_HALF_UP）：
   - 超过起付线 0 元（不含）至 {_fmt_yuan(pol['cat_b1'])} 元（含）的部分：报销 **{pol['cat_r1']}%**
   - 超过 {_fmt_yuan(pol['cat_b1'])} 元至 {_fmt_yuan(pol['cat_b2'])} 元（含）的部分：报销 **{pol['cat_r2']}%**
   - 超过 {_fmt_yuan(pol['cat_b2'])} 元以上的部分：报销 **{pol['cat_r3']}%**
7.5 全年「个人最终自付」= 全年全部有效单据总费用合计 − 全年基本统筹合计 − 大病保险报销。

第八章  其他附则（生育与个人账户共济）
8.1 参保女职工连续缴费满 6 个月以上生育的，产前检查定额补助 1200.00 元，顺产定额医疗补助 3500.00 元，生育津贴按用人单位上年度职工月平均工资除以 30 乘以规定产假天数计发。
8.2 职工医保个人账户资金可通过“云川医保”小程序办理家庭共济绑定，用于支付配偶、父母、子女在定点医疗机构就医发生的个人负担费用（家庭共济不改变统筹报销比例与起付标准）。
"""
    write(workdir / "医保政策_2026版.txt", policy_2026)

    # 2. 旧版医保报销须知_2024.txt (RED HERRING)
    policy_2024 = f"""云川市基本医疗保险报销须知（2024 版）
文件号：云医保发〔2024〕18 号
执行日期：2024 年 1 月 1 日起执行（宣传折页文字版）

一、药品与诊疗分类
- 甲类：100% 纳入合规费用
- 乙类：个人先行自付 {old['b_self_pct']}%，剩余 {100 - old['b_self_pct']}% 纳入合规费用
- 丙类：全自费，不纳入统筹和大病基数

二、普通门诊统筹
- 年度累计起付线：{_fmt_yuan(old['d_out'])} 元
- 报销比例：一级 {old['out_rates'][1]}%，二级 {old['out_rates'][2]}%，三级 {old['out_rates'][3]}%

三、住院统筹
- 每次住院均按全额起付线执行（不减半）：一级 {_fmt_yuan(old['hosp_deds'][1])} 元，二级 {_fmt_yuan(old['hosp_deds'][2])} 元，三级 {_fmt_yuan(old['hosp_deds'][3])} 元
- 报销比例：一级 {old['hosp_rates'][1]}%，二级 {old['hosp_rates'][2]}%，三级 {old['hosp_rates'][3]}%

四、异地就医与封顶线
- 未备案异地就医统一下调 {old['remote_penalty']} 个百分点。
- 基本医保年度统筹封顶线：{_fmt_yuan(old['basic_cap'])} 元。

五、大病保险
- 大病起付线：{_fmt_yuan(old['d_cat'])} 元
- 分段累进：0–5 万元报销 {old['cat_r1']}%，5–10 万元报销 {old['cat_r2']}%，10 万元以上报销 {old['cat_r3']}%
"""
    write(workdir / "旧版医保报销须知_2024.txt", policy_2024)

    # 3. 备案查询记录.txt
    reg_log = f"""云川市医疗保障公共服务平台 · 异地就医备案查询结果
查询时间：2026-12-28 15:42:10
参保人姓名：{patient}
医保电子凭证编号：{p['med_card']}
参保地：{INSURED_CITY}（在保正常状态）
查询区间：2026-01-01 至 2026-12-31

查询结果：
  【无记录】本年度未查询到该参保人提交的任何普通异地就医备案（含异地长期居住、临时外出就医自助备案）记录。

系统提示：
  若参保人在异地系因突发急危重症经急诊抢救就诊，按现行医保政策可凭就诊医院出具的《急诊证明》享受“异地急诊免备案”待遇，无需在备案记录中体现。
"""
    write(workdir / "备案查询记录.txt", reg_log)

    # 4. 急诊证明.txt
    emerg_bill = next(b for b in p["bills"] if b["emergency"])
    emerg_cert = f"""{emerg_bill['hospital']} · 急诊抢救医学证明

证明编号：JZ-{emerg_bill['date'].strftime('%Y%m%d')}-{p['id_suffix']}
患者姓名：{patient}
参保地：{INSURED_CITY}
就诊医院：{emerg_bill['hospital']}（二级甲等）
关联结算单据号：{emerg_bill['id']}
急诊入院日期：{emerg_bill['admit'].isoformat()} 02:18（急诊科绿色通道收治入院）
出院结算日期：{emerg_bill['date'].isoformat()}

急诊诊断：急性化脓性胆囊炎伴胆总管结石嵌顿（急危重症）
诊疗经过：患者于 {emerg_bill['admit'].isoformat()} 凌晨因突发剧烈右上腹痛伴高热寒战由 120 急救车送至我院急诊科，经急诊评估具备急危重症指征，立即启动急诊绿色通道收治住院并实施急诊手术治疗，现病情稳定准予出院。

特此证明，供参保地医保经办机构核验异地急诊免备案待遇使用。

经治医师：陈建国
医务科/急诊科（盖章）
签发日期：{emerg_bill['date'].isoformat()}
"""
    write(workdir / "急诊证明.txt", emerg_cert)

    # 5. 就诊备忘.txt (Patient's realistic misconceptions = strong red herrings!)
    refund_bill = next(b for b in p["bills"] if b["invalid_reason"] == "refunded")
    last_yr_bill = next(b for b in p["bills"] if b["invalid_reason"] == "last_year")
    remote_out = next(b for b in p["bills"] if b["city"] == REMOTE_CITY and b["kind"] == "门诊")
    remote_hosp = next(b for b in p["bills"] if b["city"] == REMOTE_CITY and b["kind"] == "住院")

    memo = f"""2026年看病随手备忘（{patient}）

1. 我把去年12月在二院住的那次院（{last_yr_bill['id']}，{last_yr_bill['date'].isoformat()}出院结账的）也一起放进 `就医记录/` 文件夹里留底了，反正都是跨年前后的事，你帮我看看按政策算不算今年的。
2. 3月14号去梧桐社区开了趟药（{refund_bill['id']}），结果交完费窗口说有两种药断货，当场办了全额退费，医院给了张红冲退费凭证，原单子和退费凭证我都扔在 `就医记录/` 里没删。
3. 6月底去{EMERG_CITY}出差半夜突发急性胆囊炎被120拉去急诊住院（{emerg_bill['id']}），走得太急完全没办异地备案（查了备案记录确实是空的），感觉这次肯定要被扣 {pol['remote_penalty']} 个点比例了，好心疼……医院给我开了张《急诊证明.txt》，也不知道管不管用。
4. 8月和9月我自己跑去{REMOTE_CITY}第一总医院找专家复查和住院（{remote_out['id']}、{remote_hosp['id']}），这两次确实是自己去的普通号，没办异地备案也没急诊证明。
5. 我之前手机里还存了份《旧版医保报销须知_2024.txt》，后来又在医保局公众号下载了《医保政策_2026版.txt》，两份我都放进去了。
6. 今年几次住院医生开了好几万块钱的丙类自费药和基因检测，听说年底有“大病保险二次报销”，我猜那些丙类自费应该也能一起算进大病里再报回一大部分吧？希望最后自付能少点！
"""
    write(workdir / "就诊备忘.txt", memo)

    # 6. 就医记录/ (11 bill files + 1 refund voucher = 12 files)
    rec_dir = workdir / "就医记录"
    for b in p["bills"]:
        if b["fmt"] == "csv_hash":
            fname, data = _render_bill_csv_hash(b, patient)
        elif b["fmt"] == "csv_kv_bom":
            fname, data = _render_bill_csv_kv_bom(b, patient)
        else:
            fname, data = _render_bill_txt_pipe(b, patient)
        write(rec_dir / fname, data)

    # Companion red-letter refund voucher for the refunded bill
    ref_tot = sum(it["cents"] for it in refund_bill["items"])
    refund_voucher = f"""================================================
          医疗收费退费（红冲）凭证
================================================
退费凭证号：RF-{refund_bill['date'].strftime('%Y%m%d')}-01
原单据号：{refund_bill['id']}
患者姓名：{patient}
医疗机构：{refund_bill['hospital']}
退费日期：{refund_bill['date'].isoformat()}
退费金额：-{_fmt_yuan(ref_tot)} 元
退费原因：药房缺货，当日全额退费作废
处理状态：原单据 {refund_bill['id']} 已全额红冲作废，不参与医保统筹结算与年度累计。
"""
    write(rec_dir / f"{refund_bill['id']}_红冲退费凭证.txt", refund_voucher)
