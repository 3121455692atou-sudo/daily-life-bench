"""Generator for D07: family train itinerary optimization with timetable, fares,
remaining stock, cross-station transfer times, temporary adjustment notice,
and strict boarding-date child age boundary rules.

Ground truth is verified by exhaustive global search over all valid 1..3-leg
itineraries at generation time, asserting 100% unique optimality.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
from pathlib import Path
from typing import Any

from lib.common import rng, write

BOOKING_DATE = dt.date(2026, 11, 7)   # Saturday
TRAVEL_DATE = dt.date(2026, 11, 14)   # Next Saturday (weekday=5, day=14 even)
WIN_START = 8 * 60    # 08:00 inclusive
WIN_END = 20 * 60     # 20:00 inclusive

ORIGIN_CITY = "松海市"
DEST_CITY = "云岚市"

STATION_CITY: dict[str, str] = {
    "南港站": "南港市",
    "松海站": "松海市",
    "松海东站": "松海市",
    "江澜站": "江澜市",
    "江澜东站": "江澜市",
    "江澜南站": "江澜市",
    "云川站": "云川市",
    "云川北站": "云川市",
    "星河站": "星河市",
    "星河西站": "星河市",
    "白鹭站": "白鹭市",
    "云岚站": "云岚市",
    "云岚北站": "云岚市",
    "青峰站": "青峰市",
}

SAME_STATION_MIN = 20
CROSS_STATION_MIN: dict[tuple[str, str], int] = {
    ("江澜东站", "江澜南站"): 70,
    ("江澜南站", "江澜东站"): 70,
    ("江澜东站", "江澜站"): 45,
    ("江澜站", "江澜东站"): 45,
    ("江澜南站", "江澜站"): 50,
    ("江澜站", "江澜南站"): 50,
    ("云川站", "云川北站"): 55,
    ("云川北站", "云川站"): 55,
    ("星河站", "星河西站"): 60,
    ("星河西站", "星河站"): 60,
}

SURNAMES = ["林", "陈", "周", "吴", "徐", "许", "沈", "韩"]
ADULT_M_NAMES = ["志远", "明哲", "文博", "建华"]
ADULT_F_NAMES = ["静怡", "雅婷", "婉清", "思敏"]
CHILD_NAMES = ["小宇", "乐乐", "安安", "知行"]


def hm(t_min: int) -> str:
    return f"{t_min // 60:02d}:{t_min % 60:02d}"


def parse_hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def exact_age(dob: dt.date, ref: dt.date) -> int:
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def child_fare_cents(adult_cents: int, age: int) -> int:
    if age < 6:
        return 0
    if age >= 14:
        return adult_cents
    # 50% rounded UP to nearest 0.5 yuan (50 cents)
    return ((adult_cents + 99) // 100) * 50


def family_leg_cents(adult_cents: int, child_age: int) -> int:
    return 2 * adult_cents + child_fare_cents(adult_cents, child_age)


def seats_required(child_age: int) -> int:
    return 2 if child_age < 6 else 3


def rule_matches(rule: str, origin_date: dt.date) -> bool:
    if rule == "每日":
        return True
    if rule == "仅周五至周日":
        return origin_date.weekday() in (4, 5, 6)
    if rule == "仅周一至周五":
        return origin_date.weekday() in (0, 1, 2, 3, 4)
    if rule == "仅单日":
        return origin_date.day % 2 == 1
    if rule == "仅双日":
        return origin_date.day % 2 == 0
    if rule.startswith("隔日开行("):
        base_str = rule.split("(")[1].split("起")[0]
        base_d = dt.date.fromisoformat(base_str)
        diff = (origin_date - base_d).days
        return diff >= 0 and diff % 2 == 0
    raise ValueError(f"Unknown rule: {rule}")


def transfer_min_gap(st_a: str, st_b: str) -> int | None:
    if st_a == st_b:
        return SAME_STATION_MIN
    if STATION_CITY[st_a] != STATION_CITY[st_b]:
        return None
    return CROSS_STATION_MIN.get((st_a, st_b))


def _make_train(
    tid: str,
    stops: list[tuple[str, str, str, int]],
    rule: str,
    seat_specs: dict[str, tuple[int, int]],
    pair_overrides: dict[tuple[str, str, str], tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """Build a train dict with full OD fare & stock tables for all i < j stop pairs.

    seat_specs: {seat: (full_route_adult_cents, default_stock)}
    """
    n = len(stops)
    fares: dict[tuple[str, str, str], int] = {}
    stocks: dict[tuple[str, str, str], int] = {}
    # Compute elapsed minutes along stops to scale intermediate OD fares naturally
    dep0 = parse_hm(stops[0][2]) + stops[0][3] * 1440
    arr_end = parse_hm(stops[-1][1]) + stops[-1][3] * 1440
    total_dur = max(arr_end - dep0, 1)

    for i in range(n):
        u = stops[i][0]
        t_u = parse_hm(stops[i][2]) + stops[i][3] * 1440 if stops[i][2] else None
        if t_u is None:
            continue
        for j in range(i + 1, n):
            v = stops[j][0]
            t_v = parse_hm(stops[j][1]) + stops[j][3] * 1440 if stops[j][1] else None
            if t_v is None:
                continue
            ratio = (t_v - t_u) / total_dur
            for seat, (full_c, def_stock) in seat_specs.items():
                if pair_overrides and (u, v, seat) in pair_overrides:
                    fc, st = pair_overrides[(u, v, seat)]
                elif i == 0 and j == n - 1:
                    fc, st = full_c, def_stock
                else:
                    # Round to 0.5 yuan (50 cents), minimum 35 yuan
                    raw_c = int(round((full_c * ratio) / 50.0)) * 50
                    fc = max(3500, raw_c)
                    st = def_stock
                fares[(u, v, seat)] = fc
                stocks[(u, v, seat)] = st

    return {
        "id": tid,
        "stops": stops,
        "rule": rule,
        "fares": fares,
        "stocks": stocks,
    }


def _solve_exhaustive(
    trains: list[dict[str, Any]],
    notices: dict[str, Any],
    child_age: int,
    *,
    max_legs: int = 3,
) -> list[tuple[tuple[int, int, int], list[dict[str, Any]]]]:
    """Exhaustively enumerate all valid 1..max_legs itineraries from ORIGIN_CITY to DEST_CITY."""
    req_seats = seats_required(child_age)
    suspensions: list[dict[str, Any]] = notices["suspensions"]
    delays: list[dict[str, Any]] = notices["delays"]

    # Map delay adjustments active for a given (tid, origin_date, station)
    def adjusted_times(tid: str, origin_date: dt.date, station: str, arr_s: str, dep_s: str, day_off: int):
        for dl in delays:
            if dl["train"] == tid and origin_date >= dl["from_date"] and dl["station"] == station:
                arr_s = dl.get("new_arr", arr_s)
                dep_s = dl.get("new_dep", dep_s)
                day_off = dl.get("new_day", day_off)
        return arr_s, dep_s, day_off

    def is_suspended(tid: str, origin_date: dt.date) -> bool:
        for sp in suspensions:
            if sp["train"] == tid and sp["start"] <= origin_date <= sp["end"]:
                return True
        return False

    # Build all valid single-leg edges on TRAVEL_DATE
    edges_from_city: dict[str, list[dict[str, Any]]] = {}
    for tr in trains:
        tid = tr["id"]
        stops = tr["stops"]
        n = len(stops)
        for i in range(n):
            u, _, dep_s_raw, d_u_raw = stops[i]
            if not dep_s_raw:
                continue
            origin_date = TRAVEL_DATE - dt.timedelta(days=d_u_raw)
            if not rule_matches(tr["rule"], origin_date):
                continue
            if is_suspended(tid, origin_date):
                continue
            _, dep_s, d_u = adjusted_times(tid, origin_date, u, "", dep_s_raw, d_u_raw)
            dep_min = parse_hm(dep_s)
            # Boarding date check: origin_date + d_u must equal TRAVEL_DATE
            if origin_date + dt.timedelta(days=d_u) != TRAVEL_DATE:
                continue
            c_u = STATION_CITY[u]
            if c_u == ORIGIN_CITY and dep_min < WIN_START:
                continue
            for j in range(i + 1, n):
                v, arr_s_raw, _, d_v_raw = stops[j]
                if not arr_s_raw:
                    continue
                arr_s, _, d_v = adjusted_times(tid, origin_date, v, arr_s_raw, "", d_v_raw)
                # Arrival date must be TRAVEL_DATE (no next-day arrival)
                if origin_date + dt.timedelta(days=d_v) != TRAVEL_DATE:
                    continue
                arr_min = parse_hm(arr_s)
                if arr_min > WIN_END:
                    continue
                if c_u == STATION_CITY[v]:
                    continue
                # Find available seats on (u, v)
                for (su, sv, seat), adult_c in tr["fares"].items():
                    if su != u or sv != v:
                        continue
                    if tr["stocks"][(u, v, seat)] < req_seats:
                        continue
                    fam_c = family_leg_cents(adult_c, child_age)
                    edge = {
                        "train": tid,
                        "from": u,
                        "to": v,
                        "from_city": c_u,
                        "to_city": STATION_CITY[v],
                        "dep": dep_s,
                        "arr": arr_s,
                        "dep_min": dep_min,
                        "arr_min": arr_min,
                        "seat": seat,
                        "adult_cents": adult_c,
                        "family_cents": fam_c,
                    }
                    edges_from_city.setdefault(c_u, []).append(edge)

    results: list[tuple[tuple[int, int, int], list[dict[str, Any]]]] = []

    def dfs(cur_city: str, cur_station: str | None, cur_arr_min: int | None,
            visited_cities: set[str], legs: list[dict[str, Any]], total_cents: int):
        if cur_city == DEST_CITY:
            key = (total_cents, cur_arr_min, len(legs) - 1)
            results.append((key, list(legs)))
            return
        if len(legs) >= max_legs:
            return
        for e in edges_from_city.get(cur_city, []):
            if e["to_city"] in visited_cities:
                continue
            if cur_station is not None:
                gap_need = transfer_min_gap(cur_station, e["from"])
                if gap_need is None:
                    continue
                if e["dep_min"] - cur_arr_min < gap_need:
                    continue
            visited_cities.add(e["to_city"])
            legs.append(e)
            dfs(e["to_city"], e["to"], e["arr_min"], visited_cities, legs, total_cents + e["family_cents"])
            legs.pop()
            visited_cities.remove(e["to_city"])

    dfs(ORIGIN_CITY, None, None, {ORIGIN_CITY}, [], 0)
    results.sort(key=lambda x: x[0])
    return results


def scenario(seed: int) -> dict[str, Any]:
    """Generate complete parametrized train network + constructive verified optimal itinerary."""
    r = rng(seed, "d07_scenario")

    # Family info & boundary age regime (cycles across 3 distinct traps by seed % 3)
    regime = seed % 3
    surname = SURNAMES[r.randrange(len(SURNAMES))]
    dad_name = surname + ADULT_M_NAMES[r.randrange(len(ADULT_M_NAMES))]
    mom_surname = SURNAMES[(SURNAMES.index(surname) + 2) % len(SURNAMES)]
    mom_name = mom_surname + ADULT_F_NAMES[r.randrange(len(ADULT_F_NAMES))]
    child_name = surname + CHILD_NAMES[r.randrange(len(CHILD_NAMES))]

    if regime == 0:
        # Turns exact 14 ON travel day (13 on booking day) -> full adult ticket, 3 seats!
        child_dob = dt.date(2012, 11, 14)
    elif regime == 1:
        # Turns 6 TWO DAYS AFTER travel day (2026-2020=6, but 5y363d on travel day!) -> free, 2 seats!
        child_dob = dt.date(2020, 11, 16)
    else:
        # Turns exact 6 ON travel day (5 on booking day) -> half-price child ticket (ceil 0.5), 3 seats!
        child_dob = dt.date(2020, 11, 14)

    child_age = exact_age(child_dob, TRAVEL_DATE)
    req_seats = seats_required(child_age)
    low_stock = req_seats - 1  # 2 when need 3; 1 when need 2

    # Base adult sum for OPT (in cents; ends in 00 because both legs end in 50 cents!)
    base_yuan = 266 + (seed % 5) * 8  # e.g. 266, 274, 282, ...
    base_c = base_yuan * 100

    # Unique train numbers per seed (keep G108 fixed as prompt's misleading guess!)
    off = (seed % 7) * 2
    t_opt1 = f"D{312 + off}"
    t_opt2 = f"G{244 + off}" if regime == 1 else (f"T{522 + off}" if regime == 2 else f"D{356 + off}")
    t_tie1 = f"D{314 + off}"
    t_tie2 = f"G{246 + off}" if regime == 1 else (f"T{524 + off}" if regime == 2 else f"D{358 + off}")
    t_canc2 = f"D{390 + off}"
    t_delay = f"D{416 + off}"
    t_early = f"G{114 + off}"
    t_odd = f"D{204 + off}"
    t_wkday = f"D{212 + off}"
    t_alt = f"D{218 + off}"
    t_thru = f"Z{518 + off}"
    t_night = f"T{604 + off}"
    t_stock_dir = f"D{236 + off}"
    t_stock_l1 = f"D{320 + off}"
    t_stock_l2 = f"D{324 + off}"
    t_xst1_a = f"D{302 + off}"
    t_xst1_b = f"D{308 + off}"
    t_xst2_a = f"D{330 + off}"
    t_xst2_b = f"D{334 + off}"

    # Split OPT adult fare into two legs both ending in .5 yuan (50 cents)
    opt_p1 = (base_yuan // 2 + 7) * 100 + 50
    opt_p2 = base_c - opt_p1
    assert opt_p1 % 100 == 50 and opt_p2 % 100 == 50

    # Notice records (suspensions & schedule delays)
    suspensions: list[dict[str, Any]] = [
        {
            "train": "G108",
            "start": dt.date(2026, 11, 10),
            "end": dt.date(2026, 11, 20),
            "reason": "松海东至云岚北高铁区间道岔大修",
        },
        {
            "train": t_canc2,
            "start": dt.date(2026, 11, 12),
            "end": dt.date(2026, 11, 18),
            "reason": "供电接触网集中检修",
        },
        # REVERSE RED HERRING: OPT Leg 1 maintenance ALREADY ENDED on 2026-11-11 (resumed 11-12)!
        {
            "train": t_opt1,
            "start": dt.date(2026, 11, 4),
            "end": dt.date(2026, 11, 11),
            "reason": "前期线路整修（自 2026-11-12 起已恢复正常开行）",
        },
    ]
    delays: list[dict[str, Any]] = [
        {
            "train": t_delay,
            "from_date": dt.date(2026, 11, 12),
            "station": "云岚站",
            "old_arr": "19:35",
            "new_arr": "20:20",
            "new_day": 0,
            "reason": "沿线施工限速，终到云岚站时刻延后 45 分钟",
        },
    ]
    notices = {"suspensions": suspensions, "delays": delays}

    trains: list[dict[str, Any]] = []

    # ---- OPT (True Unique Optimal Itinerary) & OPT_TIE (same price, arrives 35 min later) ----
    if regime == 0:
        # Same-station transfer at 白鹭站 (gap 30 min >= 20 min)
        opt_leg1_seat, opt_leg2_seat = "二等座", "二等座"
        opt_expected = [
            (t_opt1, "松海东站", "白鹭站", "08:45", "12:10", opt_leg1_seat),
            (t_opt2, "白鹭站", "云岚北站", "12:40", "16:45", opt_leg2_seat),
        ]
        trains.append(_make_train(
            t_opt1,
            [("松海东站", "", "08:45", 0), ("白鹭站", "12:10", "12:18", 0), ("青峰站", "17:40", "", 0)],
            "每日",
            {"二等座": (opt_p1 + 14500, 6), "一等座": (opt_p1 + 26000, 10)},
            pair_overrides={
                ("松海东站", "白鹭站", "二等座"): (opt_p1, 5),
                ("松海东站", "白鹭站", "一等座"): (opt_p1 + 6500, 9),
            },
        ))
        trains.append(_make_train(
            t_opt2,
            [("白鹭站", "", "12:40", 0), ("云岚北站", "16:45", "", 0)],
            "仅周五至周日",
            {"二等座": (opt_p2, 4), "一等座": (opt_p2 + 5800, 8)},
        ))
        # Tie-breaker: same total price, arrives 35 min later (17:20 vs 16:45)
        trains.append(_make_train(
            t_tie1,
            [("松海东站", "", "09:20", 0), ("白鹭站", "12:45", "", 0)],
            "每日",
            {"二等座": (opt_p1, 9), "一等座": (opt_p1 + 6500, 10)},
        ))
        trains.append(_make_train(
            t_tie2,
            [("白鹭站", "", "13:15", 0), ("云岚北站", "17:20", "", 0)],
            "每日",
            {"二等座": (opt_p2, 9), "一等座": (opt_p2 + 5800, 10)},
        ))
    elif regime == 1:
        # Valid cross-station transfer at 云川市 (云川站 -> 云川北站, gap 65 min >= 55 min)
        # AND OPT Leg 2 has EXACTLY 2 tickets left (valid because child is 5y363d < 6, free!)
        opt_leg1_seat, opt_leg2_seat = "二等座", "二等座"
        opt_expected = [
            (t_opt1, "松海站", "云川站", "08:30", "11:50", opt_leg1_seat),
            (t_opt2, "云川北站", "云岚北站", "12:55", "16:40", opt_leg2_seat),
        ]
        trains.append(_make_train(
            t_opt1,
            [("松海站", "", "08:30", 0), ("云川站", "11:50", "11:58", 0), ("青峰站", "17:20", "", 0)],
            "每日",
            {"二等座": (opt_p1 + 15000, 7), "一等座": (opt_p1 + 26500, 10)},
            pair_overrides={
                ("松海站", "云川站", "二等座"): (opt_p1, 6),
                ("松海站", "云川站", "一等座"): (opt_p1 + 6200, 10),
            },
        ))
        trains.append(_make_train(
            t_opt2,
            [("云川北站", "", "12:55", 0), ("云岚北站", "16:40", "", 0)],
            "隔日开行(2026-11-02起)",
            {"二等座": (opt_p2, 2), "一等座": (opt_p2 + 6400, 8)},  # EXACTLY 2 tickets!
        ))
        # Tie-breaker with 8 tickets (arrives 40 min later at 17:20)
        trains.append(_make_train(
            t_tie1,
            [("松海站", "", "09:10", 0), ("云川站", "12:30", "", 0)],
            "每日",
            {"二等座": (opt_p1, 8), "一等座": (opt_p1 + 6200, 10)},
        ))
        trains.append(_make_train(
            t_tie2,
            [("云川北站", "", "13:35", 0), ("云岚北站", "17:20", "", 0)],
            "每日",
            {"二等座": (opt_p2, 8), "一等座": (opt_p2 + 6400, 10)},
        ))
    else:
        # regime == 2: exact 6yo on travel day -> 2 adult + 1 half-price child (ceil 0.5 per leg), 3 seats
        # Same-station transfer at 白鹭站, mixed seat class: Leg 1 二等座 + Leg 2 硬卧
        opt_leg1_seat, opt_leg2_seat = "二等座", "硬卧"
        opt_expected = [
            (t_opt1, "松海东站", "白鹭站", "09:05", "12:40", opt_leg1_seat),
            (t_opt2, "白鹭站", "云岚站", "13:15", "17:10", opt_leg2_seat),
        ]
        trains.append(_make_train(
            t_opt1,
            [("松海东站", "", "09:05", 0), ("白鹭站", "12:40", "12:48", 0), ("青峰站", "18:00", "", 0)],
            "每日",
            {"二等座": (opt_p1 + 14800, 6), "一等座": (opt_p1 + 26000, 10)},
            pair_overrides={
                ("松海东站", "白鹭站", "二等座"): (opt_p1, 5),
                ("松海东站", "白鹭站", "一等座"): (opt_p1 + 6400, 9),
            },
        ))
        trains.append(_make_train(
            t_opt2,
            [("白鹭站", "", "13:15", 0), ("云岚站", "17:10", "", 0)],
            "仅双日",
            {"硬卧": (opt_p2, 5), "软卧": (opt_p2 + 7200, 6)},
        ))
        # Tie-breaker: same price, arrives 35 min later (17:45)
        trains.append(_make_train(
            t_tie1,
            [("松海东站", "", "09:40", 0), ("白鹭站", "13:15", "", 0)],
            "每日",
            {"二等座": (opt_p1, 9), "一等座": (opt_p1 + 6400, 10)},
        ))
        trains.append(_make_train(
            t_tie2,
            [("白鹭站", "", "13:50", 0), ("云岚站", "17:45", "", 0)],
            "每日",
            {"硬卧": (opt_p2, 9), "软卧": (opt_p2 + 7200, 9)},
        ))

    # ---- TRAP 1: Cancelled cheap direct train G108 (teased in prompt.md) + t_canc2 ----
    trains.append(_make_train(
        "G108",
        [("松海东站", "", "09:10", 0), ("江澜东站", "11:45", "11:50", 0), ("云岚北站", "14:25", "", 0)],
        "每日",
        {"二等座": (base_c - 6200, 18), "一等座": (base_c + 2800, 12)},
    ))
    trains.append(_make_train(
        t_canc2,
        [("松海站", "", "10:25", 0), ("云岚站", "16:10", "", 0)],
        "每日",
        {"二等座": (base_c - 4600, 14), "一等座": (base_c + 3400, 10)},
    ))

    # ---- TRAP 2: Overnight +1 arrival direct train ----
    trains.append(_make_train(
        t_night,
        [("松海站", "", "18:55", 0), ("江澜站", "23:40", "23:48", 0), ("云岚站", "06:25", "", 1)],
        "每日",
        {"硬卧": (base_c - 7800, 16), "软卧": (base_c + 1200, 10)},
    ))

    # ---- TRAP 3: Wrong day-of-week / parity / every-other-day / origin-day +1 parity ----
    trains.append(_make_train(
        t_odd,
        [("松海站", "", "08:50", 0), ("云岚站", "15:40", "", 0)],
        "仅单日",
        {"二等座": (base_c - 4800, 14), "一等座": (base_c + 3800, 10)},
    ))
    trains.append(_make_train(
        t_wkday,
        [("松海东站", "", "10:15", 0), ("云岚站", "16:55", "", 0)],
        "仅周一至周五",
        {"二等座": (base_c - 4400, 12), "一等座": (base_c + 4000, 9)},
    ))
    trains.append(_make_train(
        t_alt,
        [("松海站", "", "11:00", 0), ("云岚北站", "17:30", "", 0)],
        "隔日开行(2026-11-01起)",
        {"二等座": (base_c - 4100, 11), "一等座": (base_c + 4200, 9)},
    ))
    # Origin-day +1 parity trap: departs 南港站 on Day 0 (2026-11-13 = ODD!), arrives 松海站 on Day +1 (11-14)
    # Rule is 仅双日 (by origin day!), so it does NOT run on origin date 11-13!
    trains.append(_make_train(
        t_thru,
        [("南港站", "", "21:30", 0), ("松海站", "08:18", "08:25", 1), ("云岚站", "17:45", "", 1)],
        "仅双日",
        {"硬卧": (base_c - 1000, 14), "软卧": (base_c + 9500, 8)},
        pair_overrides={
            ("松海站", "云岚站", "硬卧"): (base_c - 5200, 14),
            ("松海站", "云岚站", "软卧"): (base_c + 3500, 8),
        },
    ))

    # ---- TRAP 4: Delayed by notice past 20:00 (19:35 -> 20:20) ----
    trains.append(_make_train(
        t_delay,
        [("松海东站", "", "12:20", 0), ("云岚站", "19:35", "", 0)],
        "每日",
        {"二等座": (base_c - 3600, 15), "一等座": (base_c + 4500, 10)},
    ))

    # ---- TRAP 5: Departs too early (< 08:00) ----
    trains.append(_make_train(
        t_early,
        [("松海东站", "", "07:48", 0), ("云岚北站", "13:05", "", 0)],
        "每日",
        {"二等座": (base_c - 4000, 15), "一等座": (base_c + 4000, 10)},
    ))

    # ---- TRAP 6: Insufficient ticket stock (direct + 2nd leg of transfer) ----
    trains.append(_make_train(
        t_stock_dir,
        [("松海站", "", "09:40", 0), ("云岚站", "16:30", "", 0)],
        "每日",
        {"二等座": (base_c - 3000, low_stock), "一等座": (base_c + 5800, 12)},
    ))
    trains.append(_make_train(
        t_stock_l1,
        [("松海东站", "", "09:15", 0), ("星河站", "12:35", "", 0)],
        "每日",
        {"二等座": (base_c // 2 - 400, 14), "一等座": (base_c // 2 + 5200, 10)},
    ))
    trains.append(_make_train(
        t_stock_l2,
        [("星河站", "", "13:10", 0), ("云岚北站", "16:40", "", 0)],
        "每日",
        {"二等座": (base_c - (base_c // 2 - 400) - 1600, low_stock), "一等座": (base_c // 2 + 5600, 10)},
    ))

    # ---- TRAP 7: Same-city cross-station transfer too short ----
    # Pair A: 江澜东站 (12:10) -> 江澜南站 (13:00), gap 50 min < 70 min!
    p_x1a = (base_c - 2400) // 2
    p_x1a = (p_x1a // 50) * 50
    p_x1b = (base_c - 2400) - p_x1a
    trains.append(_make_train(
        t_xst1_a,
        [("松海站", "", "08:40", 0), ("江澜东站", "12:10", "", 0)],
        "每日",
        {"二等座": (p_x1a, 12), "一等座": (p_x1a + 5500, 10)},
    ))
    trains.append(_make_train(
        t_xst1_b,
        [("江澜南站", "", "13:00", 0), ("云岚站", "16:50", "", 0)],
        "每日",
        {"二等座": (p_x1b, 12), "一等座": (p_x1b + 5500, 10)},
    ))

    # Pair B: on regime == 1 (OPT uses 云川站->云川北站), place Pair B at 星河站->星河西站 (gap 45 < 60);
    # otherwise place Pair B at 云川站->云川北站 (gap 45 < 55).
    p_x2a = (base_c - 1800) // 2
    p_x2a = (p_x2a // 50) * 50
    p_x2b = (base_c - 1800) - p_x2a
    if regime == 1:
        trains.append(_make_train(
            t_xst2_a,
            [("松海东站", "", "09:30", 0), ("星河站", "12:45", "", 0)],
            "每日",
            {"二等座": (p_x2a, 11), "一等座": (p_x2a + 5200, 9)},
        ))
        trains.append(_make_train(
            t_xst2_b,
            [("星河西站", "", "13:30", 0), ("云岚站", "17:15", "", 0)],
            "每日",
            {"二等座": (p_x2b, 11), "一等座": (p_x2b + 5200, 9)},
        ))
    else:
        trains.append(_make_train(
            t_xst2_a,
            [("松海东站", "", "09:15", 0), ("云川站", "12:25", "", 0)],
            "每日",
            {"二等座": (p_x2a, 11), "一等座": (p_x2a + 5200, 9)},
        ))
        trains.append(_make_train(
            t_xst2_b,
            [("云川北站", "", "13:10", 0), ("云岚北站", "16:55", "", 0)],
            "每日",
            {"二等座": (p_x2b, 11), "一等座": (p_x2b + 5200, 9)},
        ))

    # ---- VALID MORE EXPENSIVE DIRECT TRAINS & REALISTIC BACKGROUND NETWORK ----
    bg_specs = [
        # Valid direct trains (clearly pricier than OPT)
        (f"G{156 + off}", [("松海东站", "", "09:20", 0), ("江澜东站", "11:40", "11:44", 0), ("云岚北站", "14:10", "", 0)],
         "每日", {"二等座": (base_c + 3400, 18), "一等座": (base_c + 12800, 12)}),
        (f"G{162 + off}", [("松海站", "", "11:30", 0), ("星河站", "13:55", "14:00", 0), ("云岚北站", "16:25", "", 0)],
         "每日", {"二等座": (base_c + 4200, 14), "一等座": (base_c + 14200, 10)}),
        (f"D{248 + off}", [("松海站", "", "10:05", 0), ("江澜站", "13:30", "13:36", 0), ("云岚站", "17:20", "", 0)],
         "每日", {"二等座": (base_c + 2200, 10), "一等座": (base_c + 9600, 8)}),
        (f"G{178 + off}", [("松海东站", "", "13:45", 0), ("云岚北站", "18:30", "", 0)],
         "仅周五至周日", {"二等座": (base_c + 4800, 15), "一等座": (base_c + 15200, 11)}),
        (f"T{560 + off}", [("松海站", "", "08:15", 0), ("江澜站", "13:10", "13:18", 0), ("云岚站", "19:20", "", 0)],
         "每日", {"硬卧": (base_c + 2800, 12), "软卧": (base_c + 11600, 8)}),
        (f"G{184 + off}", [("松海东站", "", "15:10", 0), ("云岚北站", "19:55", "", 0)],
         "仅双日", {"二等座": (base_c + 5200, 12), "一等座": (base_c + 16000, 9)}),
        # Valid connecting background trains (priced safely above OPT so no unintended shortcut)
        (f"G{260 + off}", [("松海东站", "", "08:20", 0), ("江澜东站", "10:45", "", 0)],
         "每日", {"二等座": (int(base_c * 0.56) // 50 * 50, 15), "一等座": (int(base_c * 0.85) // 50 * 50, 10)}),
        (f"G{266 + off}", [("江澜东站", "", "11:25", 0), ("云岚北站", "14:05", "", 0)],
         "每日", {"二等座": (int(base_c * 0.58) // 50 * 50, 15), "一等座": (int(base_c * 0.88) // 50 * 50, 10)}),
        (f"D{370 + off}", [("松海站", "", "10:10", 0), ("江澜站", "13:20", "", 0)],
         "每日", {"二等座": (int(base_c * 0.57) // 50 * 50, 12), "一等座": (int(base_c * 0.84) // 50 * 50, 9)}),
        (f"D{376 + off}", [("江澜站", "", "14:05", 0), ("云岚站", "17:40", "", 0)],
         "每日", {"二等座": (int(base_c * 0.57) // 50 * 50, 12), "一等座": (int(base_c * 0.84) // 50 * 50, 9)}),
        (f"D{382 + off}", [("松海站", "", "08:55", 0), ("云川站", "12:15", "", 0)],
         "仅周五至周日", {"二等座": (int(base_c * 0.58) // 50 * 50, 11), "一等座": (int(base_c * 0.86) // 50 * 50, 8)}),
        (f"G{274 + off}", [("云川北站", "", "13:30", 0), ("云岚北站", "17:05", "", 0)],
         "每日", {"二等座": (int(base_c * 0.58) // 50 * 50, 13), "一等座": (int(base_c * 0.88) // 50 * 50, 8)}),
        (f"D{398 + off}", [("松海东站", "", "10:40", 0), ("星河西站", "14:00", "", 0)],
         "每日", {"二等座": (int(base_c * 0.57) // 50 * 50, 14), "一等座": (int(base_c * 0.85) // 50 * 50, 9)}),
        (f"D{404 + off}", [("星河西站", "", "14:35", 0), ("云岚站", "18:20", "", 0)],
         "每日", {"二等座": (int(base_c * 0.57) // 50 * 50, 14), "一等座": (int(base_c * 0.85) // 50 * 50, 9)}),
        (f"G{286 + off}", [("松海东站", "", "11:15", 0), ("白鹭站", "14:10", "", 0)],
         "每日", {"二等座": (int(base_c * 0.60) // 50 * 50, 13), "一等座": (int(base_c * 0.90) // 50 * 50, 9)}),
        (f"G{292 + off}", [("白鹭站", "", "14:50", 0), ("云岚北站", "18:10", "", 0)],
         "每日", {"二等座": (int(base_c * 0.60) // 50 * 50, 13), "一等座": (int(base_c * 0.90) // 50 * 50, 9)}),
        # Cross-hub connectors (make 3-leg graph richer while safely pricier)
        (f"D{450 + off}", [("江澜站", "", "12:00", 0), ("星河站", "14:20", "", 0)],
         "每日", {"二等座": (int(base_c * 0.42) // 50 * 50, 10), "一等座": (int(base_c * 0.66) // 50 * 50, 8)}),
        (f"D{456 + off}", [("云川站", "", "12:35", 0), ("白鹭站", "14:40", "", 0)],
         "每日", {"二等座": (int(base_c * 0.44) // 50 * 50, 10), "一等座": (int(base_c * 0.68) // 50 * 50, 8)}),
        # Evening / too-late direct train (> 20:00)
        (f"G{196 + off}", [("松海东站", "", "15:50", 0), ("云岚北站", "20:25", "", 0)],
         "每日", {"二等座": (base_c - 2200, 16), "一等座": (base_c + 4800, 10)}),
    ]
    for tid, stops, rule, specs in bg_specs:
        # Ensure multi-stop background trains also have safe intermediate segment prices >= 56% of base
        ov = None
        if len(stops) == 3:
            # Make sure sub-segments aren't unrealistically cheap
            u0, u1, u2 = stops[0][0], stops[1][0], stops[2][0]
            s_main = "硬卧" if "硬卧" in specs else "二等座"
            s_hi = "软卧" if "软卧" in specs else "一等座"
            half_safe = (int(base_c * 0.56) // 50) * 50
            hi_safe = (int(base_c * 0.85) // 50) * 50
            ov = {
                (u0, u1, s_main): (half_safe, specs[s_main][1]),
                (u1, u2, s_main): (half_safe, specs[s_main][1]),
                (u0, u1, s_hi): (hi_safe, specs[s_hi][1]),
                (u1, u2, s_hi): (hi_safe, specs[s_hi][1]),
            }
        trains.append(_make_train(tid, stops, rule, specs, pair_overrides=ov))

    # Shuffle train order deterministically so OPT isn't at the top of CSV
    r.shuffle(trains)

    # ---- EXHAUSTIVE GLOBAL VERIFICATION ----
    all_valid = _solve_exhaustive(trains, notices, child_age, max_legs=3)
    assert len(all_valid) >= 2, f"seed {seed}: too few valid itineraries ({len(all_valid)})"
    best_key, best_legs = all_valid[0]
    second_key, _ = all_valid[1]
    assert best_key < second_key, f"seed {seed}: optimum not strictly unique: {best_key} vs {second_key}"

    got_sig = [(lg["train"], lg["from"], lg["to"], lg["dep"], lg["arr"], lg["seat"]) for lg in best_legs]
    assert got_sig == opt_expected, f"seed {seed}: expected OPT {opt_expected}, got {got_sig} (key={best_key})"

    return {
        "seed": seed,
        "regime": regime,
        "family": {
            "dad": (dad_name, "1986-04-12"),
            "mom": (mom_name, "1988-09-23"),
            "child": (child_name, child_dob.isoformat()),
            "child_age": child_age,
            "req_seats": req_seats,
        },
        "trains": trains,
        "notices": notices,
        "truth": {
            "regime": regime,
            "child_age": child_age,
            "req_seats": req_seats,
            "legs": best_legs,
            "total_cents": best_key[0],
            "total_yuan": best_key[0] / 100.0,
            "arrival_min": best_key[1],
            "num_transfers": best_key[2],
        },
    }


def _csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def build_files(seed: int) -> dict[str, bytes]:
    sc = scenario(seed)
    trains = sc["trains"]
    notices = sc["notices"]
    fam = sc["family"]
    files: dict[str, bytes] = {}

    # 1. 时刻表.csv
    tt_rows = []
    for tr in trains:
        for idx, (st, arr_s, dep_s, day_off) in enumerate(tr["stops"], 1):
            tt_rows.append([
                tr["id"], str(idx), st, STATION_CITY[st],
                arr_s or "--", dep_s or "--", f"+{day_off}", tr["rule"],
            ])
    files["时刻表.csv"] = _csv_bytes(
        ["车次", "站序", "车站", "所属城市", "到达时间", "出发时间", "跨日", "开行规律"],
        tt_rows,
    )

    # 2. 票价.csv & 3. 余票.csv
    fare_rows = []
    stock_rows = []
    for tr in trains:
        for (u, v, seat), fc in tr["fares"].items():
            fare_rows.append([tr["id"], u, v, seat, f"{fc / 100:.2f}"])
            stock_rows.append([tr["id"], u, v, seat, str(tr["stocks"][(u, v, seat)])])
    files["票价.csv"] = _csv_bytes(["车次", "出发站", "到达站", "席别", "成人票价"], fare_rows)
    files["余票.csv"] = _csv_bytes(["车次", "出发站", "到达站", "席别", "余票张数"], stock_rows)

    # 4. 换乘说明.txt
    transfer_text = """铁路枢纽换乘最短间隔时间说明
================================

一、同站换乘
在同一火车站内换乘（前段到达站与后段出发站完全相同）：
- 最短换乘时间：20 分钟（含，即 后段发车时间 - 前段到达时间 >= 20 分钟）。

二、同城不同站换乘
在同一城市不同火车站之间换乘，需经城市轨道交通/接驳巴士转站，最短换乘时间（含出站、交通与二次进站安检）规定如下：
- 江澜东站 <-> 江澜南站：70 分钟
- 江澜东站 <-> 江澜站：45 分钟
- 江澜南站 <-> 江澜站：50 分钟
- 云川站 <-> 云川北站：55 分钟
- 星河站 <-> 星河西站：60 分钟

说明：
1. 上述时间为硬性最短间隔（含等于，即间隔 >= 规定分钟数方可衔接）。
2. 未列出的同城站间不支持联程换乘；换乘仅限当日衔接，不可跨日。
"""
    files["换乘说明.txt"] = transfer_text.encode("utf-8")

    # 5. 购票须知.txt
    policy_text = """铁路客运购票与时刻判定须知
================================

一、时刻表跨日与开行规律判定
1. 《时刻表.csv》中「跨日」列以该车次**始发站发车日期（始发日）**为基准：
   - `+0` 表示与始发日为同一天；
   - `+1` 表示始发日的次日。
2. 车次的「开行规律」以及《铁路临时调图公告.txt》中的停运、复运、改点日期，一律按该车次的**始发日**判定：
   - 乘客在某站上车日期为 D、该站跨日标注为 `+k` 时，对应车次的始发日为 `D - k 天`；
   - 到达下车站（跨日标注为 `+m`）的实际日期为 `始发日 + m 天`（即 `D + (m - k) 天`）。
3. 开行规律含义：
   - `每日`：每天开行；
   - `仅周五至周日`：仅始发日为周五、周六或周日开行；
   - `仅周一至周五`：仅始发日为周一至周五开行；
   - `仅单日`：仅始发日为当月奇数日（1、3、5……）开行；
   - `仅双日`：仅始发日为当月偶数日（2、4、6……）开行；
   - `隔日开行(YYYY-MM-DD起)`：始发日不早于基准日，且与基准日相隔天数为偶数（0、2、4……天）时开行。

二、儿童乘车年龄与票价规则
1. 儿童年龄严格按**乘车日期当天（精确到年、月、日）**的实足周岁计算，**不按购票当天计算，也不按年份相减粗算**。
2. 购票与占座标准：
   - **未满 6 周岁（不含 6 周岁生日当天）**：可免费乘车，不单独占用席位（每名持票成年人限免费携带 1 名未满 6 周岁儿童）。
   - **年满 6 周岁（含 6 周岁生日当天）且未满 14 周岁（不含 14 周岁生日当天）**：须购买儿童优惠票，单独占用 1 个席位。
   - **年满 14 周岁（含 14 周岁生日当天）**：须购买全价成人票，单独占用 1 个席位。
3. **儿童优惠票计价公式**：
   - 所有席别（二等座、一等座、硬卧、软卧）统一按该段对应席别成人公布票价的 **50%** 计算；
   - **每段车票独立计价**：若 50% 的结果不是 0.5 元的整数倍，则**向上取整至最近的 0.5 元**（例如：单段成人票 145.50 元 → 50% 为 72.75 元 → 向上取整为 73.00 元；成人票 125.00 元 → 50% 为 62.50 元 → 仍为 62.50 元）。

三、同车同席与余票规则
1. 同一段行程内，同行全家必须乘坐同一车次、同一席别；若中途换乘，前后两段可以选用不同席别。
2. 每段车次在《余票.csv》中对应 `(车次, 出发站, 到达站, 席别)` 的余票张数必须 >= 该次出行所需占座人数（2 张或 3 张）。
"""
    files["购票须知.txt"] = policy_text.encode("utf-8")

    # 6. 家庭信息.txt
    family_text = f"""家庭出行人员信息表
================================
当前购票日期：2026-11-07（星期六）
计划乘车日期：2026-11-14（星期六，双日）
出发城市：松海市（任意火车站）
目的城市：云岚市（任意火车站）
时间要求：2026-11-14 当天 08:00（含）起出发，当天 20:00（含）前到达

乘车人名单：
1. {fam['dad'][0]}（成人，出生日期：{fam['dad'][1]}）
2. {fam['mom'][0]}（成人，出生日期：{fam['mom'][1]}）
3. {fam['child'][0]}（孩子，出生日期：{fam['child'][1]}）

备注：一家人预算优先，若孩子符合免费不占座规定则直接按免费不占座出行（买 2 张成人票），不额外给孩子购座。
"""
    files["家庭信息.txt"] = family_text.encode("utf-8")

    # 7. 铁路临时调图公告.txt
    notice_lines = [
        "松海铁路局临时调图及停运公告（第 2026-1105 号）",
        "发布日期：2026-11-05",
        "================================================",
        "因冬季线路集中检修与施工限速，以下列车运行图临时调整（以下所有日期均按列车**始发日**计，原纸质/导出《时刻表.csv》未同步更新，请务必以本公告为准）：",
        "",
        "一、临时停运车次",
    ]
    for i, sp in enumerate(notices["suspensions"], 1):
        notice_lines.append(
            f"{i}. {sp['train']} 次列车：{sp['start'].isoformat()} 至 {sp['end'].isoformat()}（含首尾两日）临时停运，原因：{sp['reason']}。"
        )
    notice_lines.append("")
    notice_lines.append("二、运行时刻调整车次")
    for i, dl in enumerate(notices["delays"], 1):
        notice_lines.append(
            f"{i}. {dl['train']} 次列车：自 {dl['from_date'].isoformat()} 起，到达 {dl['station']} 时刻由原 {dl['old_arr']} 调整为 {dl['new_arr']}（跨日 +{dl['new_day']}），原因：{dl['reason']}。"
        )
    notice_lines.append("")
    files["铁路临时调图公告.txt"] = ("\n".join(notice_lines)).encode("utf-8")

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
