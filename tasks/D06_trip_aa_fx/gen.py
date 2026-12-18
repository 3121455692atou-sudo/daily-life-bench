"""Generator for D06: 6-friend Japan trip AA expense splitting with multi-FX & credit card bills.

All files are generated deterministically from seed; ground truth is computed
constructively from the generated structured trip data (never by parsing files).
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from lib.common import rng, write

# 12 fictional Chinese names whose surnames strictly increase in BOTH
# Pinyin alphabetical order and UTF-8/Unicode code point order.
NAME_POOL: list[str] = [
    "丁一鸣",  # ding U+4E01
    "何知秋",  # he   U+4F55
    "侯思远",  # hou  U+4FAF
    "刘嘉宁",  # liu  U+5218
    "卢星辰",  # lu   U+5362
    "孟清和",  # meng U+5B5F
    "彭子轩",  # peng U+5F6D
    "秦若琳",  # qin  U+79E6
    "苏明澈",  # su   U+82CF
    "谢安琪",  # xie  U+8C22
    "赵景行",  # zhao U+8D75
    "郑书瑶",  # zheng U+90D1
]

CENT = Decimal("0.01")


def round_half_up_cent(val: Decimal) -> Decimal:
    return val.quantize(CENT, rounding=ROUND_HALF_UP)


def _avoid_half_cent_tie(jpy: int, rate: Decimal) -> int:
    """Nudge jpy slightly (by +10) if jpy * rate lands on an exact xx.xx5 half-cent tie."""
    while True:
        prod = Decimal(jpy) * rate
        scaled = prod * 1000
        # Check if exact half-cent tie (e.g., 12345.0 where last digit is 5 and fractional part is 0)
        if scaled == int(scaled) and abs(int(scaled)) % 10 == 5:
            jpy += 10
        else:
            return jpy


def split_cents(total_cents: int, participants: list[str], weights: dict[str, int],
                order_index: dict[str, int]) -> dict[str, int]:
    """Largest Remainder Method with deterministic name-ascending tie-break.

    For negative refunds, split abs(total_cents) and negate.
    """
    if total_cents == 0:
        return {p: 0 for p in participants}
    sign = 1 if total_cents > 0 else -1
    amt = abs(total_cents)
    total_w = sum(weights[p] for p in participants)
    floors: dict[str, int] = {}
    rems: dict[str, int] = {}
    for p in participants:
        num = amt * weights[p]
        floors[p] = num // total_w
        rems[p] = num % total_w
    leftover = amt - sum(floors.values())
    ranked = sorted(participants, key=lambda p: (-rems[p], order_index[p]))
    for i in range(leftover):
        floors[ranked[i]] += 1
    return {p: sign * floors[p] for p in participants}


def _date_plus(date_str: str, days: int) -> str:
    d = dt.date.fromisoformat(date_str) + dt.timedelta(days=days)
    return d.isoformat()


def scenario(seed: int) -> dict[str, Any]:
    """Construct complete deterministic trip scenario + exact constructive ground truth."""
    r = rng(seed, "d06_scenario")

    # Pick 6 members; sorted() equals both Unicode and Pinyin ascending order.
    members = sorted(r.sample(NAME_POOL, 6))
    order_index = {name: i for i, name in enumerate(members)}

    # Assign distinct roles deterministically
    roles = list(members)
    r.shuffle(roles)
    hotel_payer = roles[0]          # card holder 1 (hotel + pre-auth reversal + dinners)
    refund_payer = roles[1]         # card holder 2 (gift purchase + tax refund + Kobe)
    personal_card_holder = roles[2] # card holder 3 (kimono/izakaya/Kobe beef + personal card red herring)
    double_fx_person = roles[3]     # two cash exchanges + co-payer A
    late_arriver = roles[4]         # arrives Oct 2 (stays 5 nights) + co-payer B
    early_leaver = roles[5]         # leaves early (Oct 5 or Oct 6) + personal CSV red herring

    # Hotel nights: total 6 nights (2026-10-01 check-in to 2026-10-07 check-out)
    early_checkout_day = r.choice([5, 6])  # Oct 5 (4 nights) or Oct 6 (5 nights)
    early_nights = early_checkout_day - 1
    late_nights = 5  # Oct 2 to Oct 7
    hotel_nights: dict[str, int] = {}
    for m in members:
        if m == late_arriver:
            hotel_nights[m] = late_nights
        elif m == early_leaver:
            hotel_nights[m] = early_nights
        else:
            hotel_nights[m] = 6

    # Cash exchange records (换汇记录.txt)
    # Single-batch rates for 5 people
    single_rate_pool = [
        Decimal("0.0471"), Decimal("0.0474"), Decimal("0.0477"), Decimal("0.0480"),
        Decimal("0.0483"), Decimal("0.0486"), Decimal("0.0489"), Decimal("0.0493"),
    ]
    chosen_single_rates = r.sample(single_rate_pool, 5)
    # Double-batch person: 40,000 JPY at low rate + 10,000 JPY at high rate -> exact 5-decimal weighted avg
    dbl_r1 = r.choice([Decimal("0.0468"), Decimal("0.0470"), Decimal("0.0472"), Decimal("0.0474")])
    dbl_r2 = r.choice([Decimal("0.0504"), Decimal("0.0507"), Decimal("0.0510"), Decimal("0.0513")])
    dbl_jpy1, dbl_jpy2 = 40000, 10000
    dbl_cny1 = (Decimal(dbl_jpy1) * dbl_r1).quantize(CENT)
    dbl_cny2 = (Decimal(dbl_jpy2) * dbl_r2).quantize(CENT)
    dbl_weighted_rate = (dbl_cny1 + dbl_cny2) / Decimal(dbl_jpy1 + dbl_jpy2)
    # Sanity check: exact terminating decimal (5 decimal places)
    assert dbl_weighted_rate * 100000 == int(dbl_weighted_rate * 100000)

    fx_records: list[dict[str, Any]] = []
    cash_rates: dict[str, Decimal] = {}
    single_idx = 0
    banks = ["中国工商银行购汇", "招商银行柜台购汇", "中国银行外币预约", "建设银行柜台购汇", "交通银行购汇"]
    for m in members:
        if m == double_fx_person:
            fx_records.append({
                "name": m, "date": "2026-09-25", "channel": "招商银行柜台购汇",
                "jpy": dbl_jpy1, "cny": dbl_cny1, "rate": dbl_r1,
            })
            fx_records.append({
                "name": m, "date": "2026-10-04", "channel": "大阪难波外币兑换所",
                "jpy": dbl_jpy2, "cny": dbl_cny2, "rate": dbl_r2,
            })
            cash_rates[m] = dbl_weighted_rate
        else:
            rt = chosen_single_rates[single_idx]
            bank = banks[single_idx]
            single_idx += 1
            jpy_ex = r.choice([40000, 50000, 60000])
            cny_ex = (Decimal(jpy_ex) * rt).quantize(CENT)
            fx_records.append({
                "name": m, "date": f"2026-09-{r.randint(23, 28):02d}", "channel": bank,
                "jpy": jpy_ex, "cny": cny_ex, "rate": rt,
            })
            cash_rates[m] = rt

    # Helper subsets of participants
    present_day1 = [m for m in members if m != late_arriver]
    present_day5 = [m for m in members if m != early_leaver] if early_checkout_day == 5 else list(members)
    present_day6 = [m for m in members if m != early_leaver]

    def pick_sub(pool: list[str], k: int, must_include: list[str] | None = None) -> list[str]:
        must = [x for x in (must_include or []) if x in pool]
        rest = [x for x in pool if x not in must]
        chosen = must + r.sample(rest, k - len(must))
        return sorted(chosen, key=lambda x: order_index[x])

    # Build 4-person subset for E09 (refunded item)
    e09_parts = pick_sub(members, 4, [refund_payer])
    e07_parts = pick_sub(members, 3)
    e10_parts = pick_sub(members, 4)
    e13_parts = pick_sub(members, 3, [personal_card_holder])
    e14_parts = pick_sub(members, 2)
    e19_parts = pick_sub(present_day5, 4)

    # Credit card effective rates (clearly higher than cash rates by ~0.0020 - 0.0032)
    card_rates = {
        hotel_payer: Decimal("0.0508") + Decimal(r.randint(0, 6)) * Decimal("0.0001"),
        refund_payer: Decimal("0.0506") + Decimal(r.randint(0, 6)) * Decimal("0.0001"),
        personal_card_holder: Decimal("0.0510") + Decimal(r.randint(0, 6)) * Decimal("0.0001"),
    }

    def card_cny(holder: str, jpy: int, div_cents: int = 1) -> Decimal:
        raw = round_half_up_cent(Decimal(jpy) * card_rates[holder])
        if div_cents > 1:
            cents = int(raw * 100)
            cents = (cents // div_cents) * div_cents
            raw = Decimal(cents) / Decimal(100)
        return raw.quantize(CENT)

    # Choose varied amounts (deterministic per seed)
    wifi_cny = Decimal(r.choice([168, 174, 180, 192])).quantize(CENT)
    usj_cny = Decimal(r.choice([3180, 3240, 3360, 3420])).quantize(CENT)
    express_cny = Decimal(r.choice([2560, 2640, 2720, 2800])).quantize(CENT)

    hotel_jpy = r.choice([186000, 192000, 198000, 204000])
    hotel_cny = card_cny(hotel_payer, hotel_jpy)

    # E09 (original card purchase, 4 participants) & E22 (partial tax refund on card)
    # Make both CNY amounts exact multiples of 4 cents so net-vs-separate split is identical
    e09_jpy = r.choice([22400, 24000, 25600, 26800])
    e09_cny = card_cny(refund_payer, e09_jpy, div_cents=4)
    e22_jpy = -(e09_jpy // 10)  # ~10% tax refund
    e22_cny = -card_cny(refund_payer, abs(e22_jpy), div_cents=4)

    # Other card items
    e13_jpy = r.choice([16500, 17400, 18000])
    e13_cny = card_cny(personal_card_holder, e13_jpy)
    e16_jpy = r.choice([34200, 36000, 37800])
    e16_cny = card_cny(hotel_payer, e16_jpy)
    e19_jpy = r.choice([19200, 20800, 21600])
    e19_cny = card_cny(personal_card_holder, e19_jpy)
    e20_jpy = r.choice([24500, 26000, 27500])
    e20_cny = card_cny(refund_payer, e20_jpy)
    e21_jpy = r.choice([32500, 34000, 35500])
    e21_cny = card_cny(personal_card_holder, e21_jpy)
    e25_jpy = r.choice([6800, 7200, 7600])
    e25_cny = card_cny(hotel_payer, e25_jpy)

    # Cash items (avoid exact half-cent ties)
    def safe_jpy(payer: str, base: int) -> int:
        return _avoid_half_cent_tie(base, cash_rates[payer])

    e02_jpy = safe_jpy(hotel_payer, r.choice([4650, 4850, 5150]))
    e04_jpy = safe_jpy(refund_payer, r.choice([7800, 8250, 8600]))
    e05_jpy = safe_jpy(double_fx_person, r.choice([12000, 12600, 13200]))
    e06_jpy = safe_jpy(personal_card_holder, r.choice([3600, 4200, 4800]))
    e07_jpy = safe_jpy(late_arriver, r.choice([8400, 9100, 9600]))
    # Split payment E11: double_fx_person + late_arriver
    e11_jpy_a = safe_jpy(double_fx_person, r.choice([16500, 17500, 18500]))
    e11_jpy_b = safe_jpy(late_arriver, r.choice([10500, 11200, 11800]))
    e12_jpy = safe_jpy(double_fx_person, r.choice([6840, 7200, 7560]))
    e14_jpy = safe_jpy(early_leaver, r.choice([3400, 3800, 4100]))
    e15_personal_jpy = safe_jpy(early_leaver, r.choice([13800, 14500, 15200]))  # RED HERRING
    e17_jpy = safe_jpy(double_fx_person, r.choice([6900, 7400, 7800]))
    e18_jpy = safe_jpy(late_arriver, r.choice([9800, 10600, 11400]))
    e23_jpy = safe_jpy(refund_payer, r.choice([3500, 3900, 4200]))
    e24_jpy = safe_jpy(double_fx_person, r.choice([8000, 8500, 9000]))

    # Construct structured expense list
    expenses: list[dict[str, Any]] = [
        {
            "id": "E01", "date": "2026-10-01", "item": "随身Wi-Fi租赁（7天2台）", "cat": "杂项",
            "amount": wifi_cny, "currency": "CNY", "method": "支付宝",
            "payers": [(late_arriver, wifi_cny)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E02", "date": "2026-10-01", "item": "关西机场南海电铁车票（5人）", "cat": "交通",
            "amount": e02_jpy, "currency": "JPY", "method": "现金",
            "payers": [(hotel_payer, e02_jpy)], "participants": present_day1, "weights": None,
            "is_aa": True, "note": f"{late_arriver}次日到达未参与", "merchant": None, "card_cny": None,
        },
        {
            "id": "E03", "date": "2026-10-01", "item": "大阪难波精选酒店住宿（6晚）", "cat": "住宿",
            "amount": hotel_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(hotel_payer, hotel_jpy)], "participants": members, "weights": dict(hotel_nights),
            "is_aa": True, "note": "按实际入住人晚数加权分摊（见出行群确认）",
            "merchant": "NAMBA SELECT HOTEL OSAKA", "card_cny": hotel_cny,
        },
        {
            "id": "E04", "date": "2026-10-01", "item": "道顿堀拉面与章鱼烧夜宵", "cat": "餐饮",
            "amount": e04_jpy, "currency": "JPY", "method": "现金",
            "payers": [(refund_payer, e04_jpy)], "participants": present_day1, "weights": None,
            "is_aa": True, "note": f"{late_arriver}次日到达未参与", "merchant": None, "card_cny": None,
        },
        {
            "id": "E05", "date": "2026-10-02", "item": "关西ICOCA交通卡押金与首充", "cat": "交通",
            "amount": e05_jpy, "currency": "JPY", "method": "现金",
            "payers": [(double_fx_person, e05_jpy)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E06", "date": "2026-10-02", "item": "大阪城天守阁联票", "cat": "门票",
            "amount": e06_jpy, "currency": "JPY", "method": "现金",
            "payers": [(personal_card_holder, e06_jpy)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E07", "date": "2026-10-02", "item": "黑门市场海鲜拼盘加餐", "cat": "餐饮",
            "amount": e07_jpy, "currency": "JPY", "method": "现金",
            "payers": [(late_arriver, e07_jpy)], "participants": e07_parts, "weights": None,
            "is_aa": True, "note": "仅参与的3人均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E08", "date": "2026-10-02", "item": "大阪环球影城入园门票（国内平台预付）", "cat": "门票",
            "amount": usj_cny, "currency": "CNY", "method": "微信",
            "payers": [(early_leaver, usj_cny)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E09", "date": "2026-10-03", "item": "心斋桥公共伴手礼与零食采购", "cat": "购物",
            "amount": e09_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(refund_payer, e09_jpy)], "participants": e09_parts, "weights": None,
            "is_aa": True, "note": "4人拼单采购",
            "merchant": "SHINSAIBASHI GIFT & SNACK", "card_cny": e09_cny,
        },
        {
            "id": "E10", "date": "2026-10-03", "item": "环球影城快速通行证（4项）", "cat": "门票",
            "amount": express_cny, "currency": "CNY", "method": "支付宝",
            "payers": [(double_fx_person, express_cny)], "participants": e10_parts, "weights": None,
            "is_aa": True, "note": "仅购买快速通的4人均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E11", "date": "2026-10-03", "item": "难波黑毛和牛烤肉聚餐", "cat": "餐饮",
            "amount": e11_jpy_a + e11_jpy_b, "currency": "JPY", "method": "现金",
            "payers": [(double_fx_person, e11_jpy_a), (late_arriver, e11_jpy_b)],
            "participants": members, "weights": None,
            "is_aa": True, "note": "两人合付现金，各按各自换汇汇率折算后合并分摊",
            "merchant": None, "card_cny": None,
        },
        {
            "id": "E12", "date": "2026-10-04", "item": "大阪往返京都JR新快速车票", "cat": "交通",
            "amount": e12_jpy, "currency": "JPY", "method": "现金",
            "payers": [(double_fx_person, e12_jpy)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊", "merchant": None, "card_cny": None,
        },
        {
            "id": "E13", "date": "2026-10-04", "item": "京都清水寺和服租借体验", "cat": "体验",
            "amount": e13_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(personal_card_holder, e13_jpy)], "participants": e13_parts, "weights": None,
            "is_aa": True, "note": "仅体验和服的3人均摊",
            "merchant": "KYOTO KIYOMIZU KIMONO", "card_cny": e13_cny,
        },
        {
            "id": "E14", "date": "2026-10-04", "item": "京都锦市场宇治抹茶甜品", "cat": "餐饮",
            "amount": e14_jpy, "currency": "JPY", "method": "现金",
            "payers": [(early_leaver, e14_jpy)], "participants": e14_parts, "weights": None,
            "is_aa": True, "note": "2人拼单", "merchant": None, "card_cny": None,
        },
        {
            "id": "E15", "date": "2026-10-04", "item": "帮同事代购药妆保湿霜（个人代购/自费）", "cat": "个人自费",
            "amount": e15_personal_jpy, "currency": "JPY", "method": "现金",
            "payers": [(early_leaver, e15_personal_jpy)], "participants": [early_leaver], "weights": None,
            "is_aa": False, "note": "个人代购/自费，不参与AA",
            "merchant": None, "card_cny": None,
        },
        {
            "id": "E16", "date": "2026-10-04", "item": "京都鸭川寿喜烧晚餐", "cat": "餐饮",
            "amount": e16_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(hotel_payer, e16_jpy)], "participants": members, "weights": None,
            "is_aa": True, "note": "全员均摊",
            "merchant": "KAMOGAWA SUKIYAKI KYOTO", "card_cny": e16_cny,
        },
        {
            "id": "E17", "date": "2026-10-05", "item": "奈良近铁往返车票与公园鹿饼", "cat": "交通",
            "amount": e17_jpy, "currency": "JPY", "method": "现金",
            "payers": [(double_fx_person, e17_jpy)], "participants": present_day5, "weights": None,
            "is_aa": True,
            "note": (f"{early_leaver}已提前返程未参与" if early_checkout_day == 5 else "全员均摊"),
            "merchant": None, "card_cny": None,
        },
        {
            "id": "E18", "date": "2026-10-05", "item": "奈良志津香釜饭午餐", "cat": "餐饮",
            "amount": e18_jpy, "currency": "JPY", "method": "现金",
            "payers": [(late_arriver, e18_jpy)], "participants": present_day5, "weights": None,
            "is_aa": True,
            "note": (f"{early_leaver}已提前返程未参与" if early_checkout_day == 5 else "全员均摊"),
            "merchant": None, "card_cny": None,
        },
        {
            "id": "E19", "date": "2026-10-05", "item": "难波深夜居酒屋小酌", "cat": "餐饮",
            "amount": e19_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(personal_card_holder, e19_jpy)], "participants": e19_parts, "weights": None,
            "is_aa": True, "note": "仅去的4人均摊",
            "merchant": "NAMBA IZAKAYA KURO", "card_cny": e19_cny,
        },
        {
            "id": "E20", "date": "2026-10-06", "item": "神户港游船与有马温泉日归券", "cat": "门票",
            "amount": e20_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(refund_payer, e20_jpy)], "participants": present_day6, "weights": None,
            "is_aa": True, "note": f"{early_leaver}已提前返程未参与",
            "merchant": "KOBE HARBOR & ARIMA SPA", "card_cny": e20_cny,
        },
        {
            "id": "E21", "date": "2026-10-06", "item": "神户牛铁板烧午餐", "cat": "餐饮",
            "amount": e21_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(personal_card_holder, e21_jpy)], "participants": present_day6, "weights": None,
            "is_aa": True, "note": f"{early_leaver}已提前返程未参与",
            "merchant": "KOBE STEAK TEPPANYAKI", "card_cny": e21_cny,
        },
        {
            "id": "E22", "date": "2026-10-06", "item": "心斋桥采购退税返还（对应E09）", "cat": "退税/退款",
            "amount": e22_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(refund_payer, e22_jpy)], "participants": e09_parts, "weights": None,
            "is_aa": True, "is_refund": True, "ref_id": "E09",
            "note": "信用卡原路退税，按E09原参与人比例冲减",
            "merchant": "SHINSAIBASHI GIFT & SNACK TAX REFUND", "card_cny": e22_cny,
        },
        {
            "id": "E23", "date": "2026-10-06", "item": "梅田公共行李寄存与饮料补给", "cat": "杂项",
            "amount": e23_jpy, "currency": "JPY", "method": "现金",
            "payers": [(refund_payer, e23_jpy)], "participants": present_day6, "weights": None,
            "is_aa": True, "note": f"{early_leaver}已提前返程未参与", "merchant": None, "card_cny": None,
        },
        {
            "id": "E24", "date": "2026-10-07", "item": "关西机场利木津大巴送机车票", "cat": "交通",
            "amount": e24_jpy, "currency": "JPY", "method": "现金",
            "payers": [(double_fx_person, e24_jpy)], "participants": present_day6, "weights": None,
            "is_aa": True, "note": f"{early_leaver}已提前返程未参与", "merchant": None, "card_cny": None,
        },
        {
            "id": "E25", "date": "2026-10-07", "item": "关西机场候机咖啡与简餐", "cat": "餐饮",
            "amount": e25_jpy, "currency": "JPY", "method": "信用卡",
            "payers": [(hotel_payer, e25_jpy)], "participants": present_day6, "weights": None,
            "is_aa": True, "note": f"{early_leaver}已提前返程未参与",
            "merchant": "KIX TERMINAL CAFE", "card_cny": e25_cny,
        },
    ]

    # Build credit card statement entries per cardholder (including red herrings!)
    card_bills: dict[str, list[dict[str, Any]]] = {
        hotel_payer: [],
        refund_payer: [],
        personal_card_holder: [],
    }
    for exp in expenses:
        if exp["method"] == "信用卡":
            holder = exp["payers"][0][0]
            post_delay = 2 if exp["date"] in ("2026-10-01", "2026-10-03", "2026-10-06") else 1
            status = "已入账退款" if exp.get("is_refund") else "已入账"
            remark = f"对应{exp['ref_id']}原路退税" if exp.get("is_refund") else "境外消费（含货币转换费）"
            card_bills[holder].append({
                "tx_date": exp["date"],
                "post_date": _date_plus(exp["date"], post_delay),
                "merchant": exp["merchant"],
                "currency": "JPY",
                "orig_amt": exp["amount"],
                "cny_amt": exp["card_cny"],
                "status": status,
                "remark": remark,
            })

    # Red herring 1 on hotel_payer's bill: reversed 30,000 JPY hotel deposit pre-auth
    preauth_jpy = 30000
    preauth_cny = card_cny(hotel_payer, preauth_jpy)
    card_bills[hotel_payer].append({
        "tx_date": "2026-10-01",
        "post_date": "2026-10-01",
        "merchant": "NAMBA SELECT HOTEL DEPOSIT AUTH",
        "currency": "JPY",
        "orig_amt": preauth_jpy,
        "cny_amt": preauth_cny,
        "status": "已撤销",
        "remark": "酒店入住押金预授权（退房时已撤销，不计入本期应还）",
    })

    # Red herring 2 on personal_card_holder's bill: personal purchase on same day (10-04) not in AA
    pers_card_jpy = r.choice([18600, 19800, 21400])
    pers_card_cny = card_cny(personal_card_holder, pers_card_jpy)
    card_bills[personal_card_holder].append({
        "tx_date": "2026-10-04",
        "post_date": "2026-10-06",
        "merchant": "YODOBASHI CAMERA KYOTO",
        "currency": "JPY",
        "orig_amt": pers_card_jpy,
        "cny_amt": pers_card_cny,
        "status": "已入账",
        "remark": "境外消费（含货币转换费）",
    })

    # Sort each statement chronologically
    for holder in card_bills:
        card_bills[holder].sort(key=lambda x: (x["tx_date"], x["post_date"], x["merchant"]))

    # Constructive ground truth calculation (exact integer cents)
    paid_cents = {m: 0 for m in members}
    owed_cents = {m: 0 for m in members}

    for exp in expenses:
        if not exp["is_aa"]:
            continue
        if exp["currency"] == "CNY":
            holder, amt = exp["payers"][0]
            c = int((Decimal(amt) * 100).to_integral_value())
            paid_cents[holder] += c
            total_c = c
        elif exp["method"] == "信用卡":
            holder = exp["payers"][0][0]
            c = int((exp["card_cny"] * 100).to_integral_value())
            paid_cents[holder] += c
            total_c = c
        else:
            # JPY cash (1 or 2 payers)
            total_c = 0
            for payer, jpy_part in exp["payers"]:
                cny_part = round_half_up_cent(Decimal(jpy_part) * cash_rates[payer])
                c = int((cny_part * 100).to_integral_value())
                paid_cents[payer] += c
                total_c += c

        parts = exp["participants"]
        weights = exp["weights"] if exp["weights"] is not None else {p: 1 for p in parts}
        shares = split_cents(total_c, parts, weights, order_index)
        for p, s in shares.items():
            owed_cents[p] += s

    net_cents = {m: paid_cents[m] - owed_cents[m] for m in members}
    assert sum(net_cents.values()) == 0
    assert any(v > 0 for v in net_cents.values()) and any(v < 0 for v in net_cents.values())

    return {
        "seed": seed,
        "members": members,
        "order_index": order_index,
        "roles": {
            "hotel_payer": hotel_payer,
            "refund_payer": refund_payer,
            "personal_card_holder": personal_card_holder,
            "double_fx_person": double_fx_person,
            "late_arriver": late_arriver,
            "early_leaver": early_leaver,
            "early_checkout_day": early_checkout_day,
        },
        "hotel_nights": hotel_nights,
        "fx_records": fx_records,
        "cash_rates": cash_rates,
        "expenses": expenses,
        "card_bills": card_bills,
        "preauth_jpy": preauth_jpy,
        "preauth_cny": preauth_cny,
        "pers_card_jpy": pers_card_jpy,
        "pers_card_cny": pers_card_cny,
        "truth": {
            "members": members,
            "paid": {m: (Decimal(paid_cents[m]) / Decimal(100)).quantize(CENT) for m in members},
            "owed": {m: (Decimal(owed_cents[m]) / Decimal(100)).quantize(CENT) for m in members},
            "net": {m: (Decimal(net_cents[m]) / Decimal(100)).quantize(CENT) for m in members},
            "paid_cents": paid_cents,
            "owed_cents": owed_cents,
            "net_cents": net_cents,
        },
    }


def _csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def build_files(seed: int) -> dict[str, bytes]:
    """Generate exact relative-path -> bytes mapping for the workdir."""
    sc = scenario(seed)
    members = sc["members"]
    roles = sc["roles"]
    files: dict[str, bytes] = {}

    # 1. 记账.csv
    exp_rows = []
    for e in sc["expenses"]:
        if len(e["payers"]) == 1:
            payer_str = e["payers"][0][0]
        else:
            payer_str = "+".join(f"{p}:{a}" for p, a in e["payers"])
        if not e["is_aa"]:
            part_str = f"{e['payers'][0][0]}（自费）"
        elif e.get("ref_id"):
            part_str = f"同{e['ref_id']}"
        elif len(e["participants"]) == len(members):
            part_str = "全员"
        else:
            part_str = "、".join(e["participants"])
        amt_str = f"{e['amount']:.2f}" if e["currency"] == "CNY" else str(e["amount"])
        exp_rows.append([
            e["id"], e["date"], e["item"], e["cat"], amt_str, e["currency"],
            e["method"], payer_str, part_str, e["note"],
        ])
    files["记账.csv"] = _csv_bytes(
        ["编号", "日期", "项目", "分类", "金额", "币种", "支付方式", "付款人", "参与人", "分摊说明"],
        exp_rows,
    )

    # 2. 信用卡账单/<name>_账单.csv
    for holder, entries in sc["card_bills"].items():
        bill_rows = []
        for b in entries:
            bill_rows.append([
                b["tx_date"], b["post_date"], b["merchant"], b["currency"],
                str(b["orig_amt"]), f"{b['cny_amt']:.2f}", b["status"], b["remark"],
            ])
        files[f"信用卡账单/{holder}_账单.csv"] = _csv_bytes(
            ["交易日", "入账日", "商户名称", "原币币种", "原币金额", "入账人民币", "交易状态", "备注"],
            bill_rows,
        )

    # 3. 换汇记录.txt
    fx_lines = [
        "日本行前及旅途日元现金换汇记录",
        "================================",
        "说明：以下为 6 位成员实际购汇/兑换日元现金的凭证汇总，实际支出人民币已含全部银行/兑换手续费。",
        "",
        "姓名 | 日期 | 渠道 | 换得日元(JPY) | 实际支出人民币(CNY) | 单笔折合汇率",
        "-----|------|------|---------------|---------------------|------------",
    ]
    for rec in sc["fx_records"]:
        fx_lines.append(
            f"{rec['name']} | {rec['date']} | {rec['channel']} | {rec['jpy']} | {rec['cny']:.2f} | {rec['rate']:.4f}"
        )
    fx_lines.append("")
    files["换汇记录.txt"] = ("\n".join(fx_lines)).encode("utf-8")

    # 4. 出行群摘录.txt (realistic chat with multiple red herrings resolved by cross-checking)
    hp = roles["hotel_payer"]
    rp = roles["refund_payer"]
    pch = roles["personal_card_holder"]
    dfx = roles["double_fx_person"]
    la = roles["late_arriver"]
    el = roles["early_leaver"]
    eco_day = roles["early_checkout_day"]
    nights = sc["hotel_nights"]
    total_nights = sum(nights.values())
    stay6 = [m for m in members if nights[m] == 6]
    stay6_str = "、".join(stay6)
    e09 = [e for e in sc["expenses"] if e["id"] == "E09"][0]
    e22 = [e for e in sc["expenses"] if e["id"] == "E22"][0]
    rough_refund_guess = int(abs(e22["amount"]) * 0.05)

    chat_text = f"""「关西七日游」微信群聊天摘录（2026年10月）
================================================

[2026-10-01 22:15] {hp}：
今天入住大阪难波精选酒店把 6 晚房费一次性刷我信用卡付完了（记在 E03）。另外前台还刷了我同一张卡一笔 {sc['preauth_jpy']} 日元的入住押金预授权，说退房会自动撤销。

[2026-10-02 10:20] {la}：
终于落地大阪赶上大部队了！昨天（10-01）我没到，机场车票和夜宵就没算我；酒店我也是从今天（10-02）入住到 10-07 退房，一共住 5 晚。

[2026-10-03 21:40] {el}：
各位抱歉，公司临时通知有急会，我必须提前改签回国，酒店住到 10-0{eco_day} 上午就退房了（10-01 入住到 10-0{eco_day} 退房，共住 {nights[el]} 晚），后面的行程我就先撤啦。

[2026-10-04 19:30] {pch}：
说一声哈，今天（10-04）在京都除了刷卡帮大家付了和服体验（E13），我自己路过 Yodobashi 刷同一张卡买了副耳机（{sc['pers_card_jpy']} 日元），是我自己留着用的，没有记进公账，回头对账单别算成大家的！

[2026-10-04 20:05] {el}：
我也是，今天顺手帮同事代购了一瓶保湿霜，为了怕自己忘金额随手记在记账 App 里了（E15），已经标了个人代购/自费，大家算 AA 的时候直接跳过那行就行。

[2026-10-06 16:10] {la}：
大家马上回国了，回头算账日元汇率怎么算呀？我看最近大概 0.05 左右，要不干脆所有日元消费统一按 0.05 折算算了，省得一个个核对？

[2026-10-06 16:14] {dfx}：
别统一按 0.05 呀！我现金分两次换的，国内换的多、汇率才 0.047 左右，在大阪补换那点虽然贵些，加起来大概平均 0.049 吧？算了别瞎估，还是按实际换汇记录加权算最公平。而且刷卡汇率带手续费比现金高不少呢。

[2026-10-06 16:18] {hp}：
同意，这次花销大，别拍脑袋按 0.05 算。我们按群公告里的《规则.txt》正式口径来：刷卡消费看各自银行账单里的实际入账人民币，现金消费按付款人各自在《换汇记录.txt》里的实际汇率（多次换汇按加权平均）折算。

[2026-10-06 16:22] {rp}：
对了提醒一下，10-03 在心斋桥买的伴手礼零食（E09，我们 4 个人拼单那笔）今天办退税退回我信用卡了，原币退了 {abs(e22['amount'])} 日元，大概折合人民币 {rough_refund_guess} 块左右吧？具体数额别猜了，我已经把银行账单导出来放在《信用卡账单/》里了，也在《记账.csv》补了一行 E22，按我信用卡账单实际入账的退款人民币冲减 E09 原来那 4 个人的账！

[2026-10-07 11:30] {hp}：
退房确认过了，之前刷的 {sc['preauth_jpy']} 日元酒店押金预授权前台已经当场撤销，账单里状态显示「已撤销」，算账千万别把那笔押金算进公账。

[2026-10-07 14:05] {la}：
酒店住宿费 E03 是不是 6 个人直接平摊呀？

[2026-10-07 14:08] {hp}：
不是平摊！按实际入住人晚数加权分摊，大家核对一下最终确认的入住晚数（总计 6 晚，10-01 入住至 10-07 退房）：
- {stay6_str}：各住 6 晚
- {la}：10-02 入住、10-07 退房，住 {nights[la]} 晚
- {el}：10-01 入住、10-0{eco_day} 退房，住 {nights[el]} 晚
六人合计 {total_nights} 人晚，E03 住宿费按各自人晚数占总人晚数（{total_nights}）的比例分摊。大家都确认没问题就按《规则.txt》出最终结算表和转账方案！

[2026-10-07 14:15] 全员：
收到，确认无误！
"""
    files["出行群摘录.txt"] = chat_text.encode("utf-8")

    # 5. 规则.txt (100% unambiguous formal AA settlement specification)
    member_list_str = "、".join(members)
    rules_text = f"""关西七日游 AA 正式结算规则
================================

一、参与成员与排序基准
本次旅行公账共 6 位成员，按姓名升序排列如下（拼音升序与程序字符升序完全一致）：
1. {members[0]}
2. {members[1]}
3. {members[2]}
4. {members[3]}
5. {members[4]}
6. {members[5]}
（后续所有涉及「按姓名升序」的输出排序及尾差顺位，均以此顺序为准：{member_list_str}。）

二、公账纳入与排除范围
1. 以《记账.csv》中记录的公共消费为准，但其中明确标明「个人代购/自费/不参与AA」的记录（如 E15）不计入公账（既不计入付款人的实付金额，也不计入任何人的应付金额）。
2. 《信用卡账单/》仅用于查询《记账.csv》中「支付方式=信用卡」各笔公账消费的实际入账人民币金额：
   - 账单中交易状态为「已撤销」或「已冲正」的预授权押金，一律不计入公账；
   - 账单中未列入《记账.csv》公账的个人自费刷卡消费，一律不计入公账。
3. 群聊中任何口头估算汇率（如 0.05）或口头估算退款金额均作废，一律以本规则及正式凭证为准。

三、多币种折算规则
1. 人民币（CNY）消费：直接使用账面人民币金额。
2. 日元（JPY）信用卡消费：一律以对应付款人在《信用卡账单/》中该笔交易的「入账人民币」金额为准（含银行汇差与货币转换费）。核对匹配时依据付款人、交易日（注意账单「入账日」通常比交易日晚 1～2 天）、原币金额与商户描述匹配；不得用现金汇率或估算汇率替代。
3. 日元（JPY）现金消费：按付款人各自在《换汇记录.txt》中的实际换汇汇率折算为人民币，每笔四舍五入（ROUND_HALF_UP，逢五进一）精确到分（0.01 元）。
   - 若某人分多次换汇，必须使用该人的**加权平均汇率**，即：
     `加权平均汇率 = 该人全部换汇记录的实际支出人民币总额 ÷ 该人全部换汇记录的换得日元总额`
     （不取多次汇率的简单算术平均，也不按先后顺序分批扣减）。
4. 两人合付消费（付款人列格式为 `甲:金额1+乙:金额2`）：
   - 两位付款人各自垫付的部分分别按各自对应的支付方式与汇率折算为人民币，并各自四舍五入（ROUND_HALF_UP）精确到分；
   - 两人折算后的人民币分别计入各自的「实付金额」，两者人民币之和即为该笔消费的折算总人民币金额，再按参与人规则分摊。

四、分摊与尾差规则
1. 普通消费：按《记账.csv》中「参与人」所列成员等权均摊（权重均为 1；「全员」指全部 6 人）。
2. 酒店住宿（E03）：按《出行群摘录.txt》最终确认的 6 人实际入住晚数加权分摊（每人权重 = 该人实际入住晚数）。
3. 退税/退款冲减（如 E22 对应 E09）：
   - 退款金额以信用卡账单实际入账的人民币退款金额（负值）为准；
   - 该负值计入原付款人的「实付金额」（即扣减其净实付），同时按对应原消费（E09）的参与人与分摊比例扣减各原参与人的「应付金额」（计算时对绝对值套用下述分摊与尾差规则后取负）。
4. 精确到分的尾差处理（最大余数法）：
   - 设某笔消费折算总金额为 `C` 分（整数），参与人权重为 `w_i`，总权重 `W = sum(w_i)`；
   - 每位参与人先获得基础份额 `floor(C * w_i / W)` 分；
   - 剩余 `k = C - sum(floor)` 分，按余数 `(C * w_i) mod W` 从大到小排序，依次给前 `k` 人各加 1 分；
   - 若多位参与人余数相同，则按姓名升序（{member_list_str}）排在前面者优先加 1 分。

五、结算表与转账方案要求
1. 每个人始终满足：`净额 = 实付金额 - 应付金额`（正数表示应收，负数表示应付），6 人净额之和严格等于 `0.00`。
2. 最终需提供不超过 5 笔的转账方案（每笔金额 > 0 且精确到分），执行全部转账后每个人净额归零。
"""
    files["规则.txt"] = rules_text.encode("utf-8")

    return files


def render(workdir: Path, seed: int) -> None:
    for rel, data in build_files(seed).items():
        write(workdir / rel, data)


def expected_hashes(seed: int) -> dict[str, str]:
    return {
        rel: hashlib.sha256(data).hexdigest()
        for rel, data in build_files(seed).items()
    }


def truth(seed: int) -> dict[str, Any]:
    return scenario(seed)["truth"]
