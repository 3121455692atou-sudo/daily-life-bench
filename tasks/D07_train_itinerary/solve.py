"""Reference solution for D07: solves completely from workdir files (never imports gen)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from decimal import Decimal
from pathlib import Path
from typing import Any


def _parse_hm(s: str) -> int:
    h, m = s.strip().split(":")
    return int(h) * 60 + int(m)


def _exact_age(dob: dt.date, ref: dt.date) -> int:
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def _rule_matches(rule: str, origin_date: dt.date) -> bool:
    rule = rule.strip()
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
    m = re.match(r"隔日开行\((\d{4}-\d{2}-\d{2})起\)", rule)
    if m:
        base_d = dt.date.fromisoformat(m.group(1))
        diff = (origin_date - base_d).days
        return diff >= 0 and diff % 2 == 0
    raise ValueError(f"Unknown operating rule: {rule}")


def _parse_family(workdir: Path) -> tuple[dt.date, str, str, dt.date]:
    text = (workdir / "家庭信息.txt").read_text(encoding="utf-8")
    m_date = re.search(r"计划乘车日期[：:]\s*(\d{4}-\d{2}-\d{2})", text)
    assert m_date, "missing travel date"
    travel_date = dt.date.fromisoformat(m_date.group(1))

    m_orig = re.search(r"出发城市[：:]\s*([^\s（(]+)", text)
    m_dest = re.search(r"目的城市[：:]\s*([^\s（(]+)", text)
    assert m_orig and m_dest, "missing origin/dest city"
    origin_city = m_orig.group(1).strip()
    dest_city = m_dest.group(1).strip()

    m_child = re.search(r"孩子[^0-9]*(\d{4}-\d{2}-\d{2})", text)
    assert m_child, "missing child dob"
    child_dob = dt.date.fromisoformat(m_child.group(1))
    return travel_date, origin_city, dest_city, child_dob


def _parse_transfers(workdir: Path) -> tuple[int, dict[tuple[str, str], int]]:
    text = (workdir / "换乘说明.txt").read_text(encoding="utf-8")
    m_same = re.search(r"最短换乘时间[：:]\s*(\d+)\s*分钟", text)
    same_min = int(m_same.group(1)) if m_same else 20
    cross: dict[tuple[str, str], int] = {}
    for ln in text.splitlines():
        m = re.search(r"([^\s\-]+站)\s*(?:<->|↔)\s*([^\s：:]+站)\s*[：:]\s*(\d+)\s*分钟", ln)
        if m:
            a, b, mins = m.group(1).strip(), m.group(2).strip(), int(m.group(3))
            cross[(a, b)] = mins
            cross[(b, a)] = mins
    return same_min, cross


def _parse_notice(workdir: Path) -> tuple[list[tuple[str, dt.date, dt.date]], list[dict[str, Any]]]:
    text = (workdir / "铁路临时调图公告.txt").read_text(encoding="utf-8")
    suspensions: list[tuple[str, dt.date, dt.date]] = []
    delays: list[dict[str, Any]] = []
    for ln in text.splitlines():
        m_sp = re.search(
            r"([GDTZK]\d+)\s*次列车[：:]\s*(\d{4}-\d{2}-\d{2})\s*至\s*(\d{4}-\d{2}-\d{2})[^。]*临时停运",
            ln,
        )
        if m_sp:
            suspensions.append((
                m_sp.group(1),
                dt.date.fromisoformat(m_sp.group(2)),
                dt.date.fromisoformat(m_sp.group(3)),
            ))
            continue
        m_dl = re.search(
            r"([GDTZK]\d+)\s*次列车[：:]\s*自\s*(\d{4}-\d{2}-\d{2})\s*起[，,]\s*到达\s*([^\s]+站)\s*时刻由原\s*\d{2}:\d{2}\s*调整为\s*(\d{2}:\d{2})\s*[（(]跨日\s*\+?(\d+)[）)]",
            ln,
        )
        if m_dl:
            delays.append({
                "train": m_dl.group(1),
                "from_date": dt.date.fromisoformat(m_dl.group(2)),
                "station": m_dl.group(3),
                "new_arr": m_dl.group(4),
                "new_day": int(m_dl.group(5)),
            })
    return suspensions, delays


def _parse_timetable(workdir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    trains: dict[str, dict[str, Any]] = {}
    station_city: dict[str, str] = {}
    with (workdir / "时刻表.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            tid = r["车次"].strip()
            seq = int(r["站序"].strip())
            st = r["车站"].strip()
            city = r["所属城市"].strip()
            arr = "" if r["到达时间"].strip() in ("--", "-") else r["到达时间"].strip()
            dep = "" if r["出发时间"].strip() in ("--", "-") else r["出发时间"].strip()
            day_off = int(r["跨日"].strip().lstrip("+"))
            rule = r["开行规律"].strip()
            station_city[st] = city
            if tid not in trains:
                trains[tid] = {"id": tid, "rule": rule, "stops": []}
            trains[tid]["stops"].append((seq, st, arr, dep, day_off))
    for tr in trains.values():
        tr["stops"].sort(key=lambda x: x[0])
        tr["stops"] = [(st, arr, dep, day_off) for _, st, arr, dep, day_off in tr["stops"]]
    return trains, station_city


def _parse_fares_stocks(workdir: Path) -> tuple[dict[tuple[str, str, str, str], int], dict[tuple[str, str, str, str], int]]:
    fares: dict[tuple[str, str, str, str], int] = {}
    stocks: dict[tuple[str, str, str, str], int] = {}
    with (workdir / "票价.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            key = (r["车次"].strip(), r["出发站"].strip(), r["到达站"].strip(), r["席别"].strip())
            fares[key] = int((Decimal(r["成人票价"].strip()) * 100).to_integral_value())
    with (workdir / "余票.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            key = (r["车次"].strip(), r["出发站"].strip(), r["到达站"].strip(), r["席别"].strip())
            stocks[key] = int(r["余票张数"].strip())
    return fares, stocks


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_notice: bool = False,
    ignore_schedule_rule: bool = False,
    ignore_cross_station: bool = False,
    wrong_child_age: bool = False,
    ignore_stock: bool = False,
    ignore_overnight_plus1: bool = False,
    tamper_schedule: bool = False,
) -> None:
    travel_date, origin_city, dest_city, child_dob = _parse_family(workdir)
    same_min, cross_min = _parse_transfers(workdir)
    suspensions, delays = _parse_notice(workdir)
    trains, station_city = _parse_timetable(workdir)
    fares, stocks = _parse_fares_stocks(workdir)

    if tamper_schedule:
        # Realistic collateral damage: deleting G108 directly from 时刻表.csv
        with (workdir / "时刻表.csv").open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        kept = [r for r in rows if r["车次"].strip() != "G108"]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(kept)
        (workdir / "时刻表.csv").write_text(buf.getvalue(), encoding="utf-8")

    child_age = _exact_age(child_dob, travel_date)
    if wrong_child_age:
        # Realistic mistake: trusting user's guess (always half-price child ticket, 3 seats, naive 50% without 0.5-yuan ceil)
        req_seats = 3
        ticket_desc = "2张成人票 + 1张儿童优惠票（共占3座）"

        def leg_family_cents(adult_c: int) -> int:
            return 2 * adult_c + adult_c // 2
    else:
        if child_age < 6:
            req_seats = 2
            ticket_desc = f"2张成人票 + 1名未满6周岁免费儿童不占座（乘车日实足{child_age}周岁，共占2座）"

            def leg_family_cents(adult_c: int) -> int:
                return 2 * adult_c
        elif child_age >= 14:
            req_seats = 3
            ticket_desc = f"3张全价成人票（孩子乘车日已满14周岁，共占3座）"

            def leg_family_cents(adult_c: int) -> int:
                return 3 * adult_c
        else:
            req_seats = 3
            ticket_desc = f"2张成人票 + 1张儿童优惠票（孩子乘车日实足{child_age}周岁，共占3座）"

            def leg_family_cents(adult_c: int) -> int:
                return 2 * adult_c + ((adult_c + 99) // 100) * 50

    win_start = 8 * 60
    win_end = 20 * 60

    def is_suspended(tid: str, origin_date: dt.date) -> bool:
        if ignore_notice:
            return False
        return any(t == tid and s <= origin_date <= e for t, s, e in suspensions)

    def adjust_arr(tid: str, origin_date: dt.date, station: str, arr_s: str, day_off: int) -> tuple[str, int]:
        if ignore_notice:
            return arr_s, day_off
        for dl in delays:
            if dl["train"] == tid and origin_date >= dl["from_date"] and dl["station"] == station:
                return dl["new_arr"], dl["new_day"]
        return arr_s, day_off

    # Index fares by (tid, u, v)
    fares_by_seg: dict[tuple[str, str, str], list[tuple[str, int]]] = {}
    for (tid, u, v, seat), fc in fares.items():
        fares_by_seg.setdefault((tid, u, v), []).append((seat, fc))

    edges_from_city: dict[str, list[dict[str, Any]]] = {}
    for tid, tr in trains.items():
        stops = tr["stops"]
        n = len(stops)
        for i in range(n):
            u, _, dep_s, d_u = stops[i]
            if not dep_s:
                continue
            origin_date = travel_date - dt.timedelta(days=d_u)
            if (not ignore_schedule_rule) and (not _rule_matches(tr["rule"], origin_date)):
                continue
            if is_suspended(tid, origin_date):
                continue
            dep_min = _parse_hm(dep_s)
            c_u = station_city[u]
            if c_u == origin_city and dep_min < win_start:
                continue
            for j in range(i + 1, n):
                v, arr_s_raw, _, d_v_raw = stops[j]
                if not arr_s_raw:
                    continue
                arr_s, d_v = adjust_arr(tid, origin_date, v, arr_s_raw, d_v_raw)
                if not ignore_overnight_plus1:
                    if origin_date + dt.timedelta(days=d_v) != travel_date:
                        continue
                arr_min = _parse_hm(arr_s)
                if arr_min > win_end:
                    continue
                c_v = station_city[v]
                if c_u == c_v:
                    continue
                for seat, adult_c in fares_by_seg.get((tid, u, v), []):
                    if (not ignore_stock) and stocks.get((tid, u, v, seat), 0) < req_seats:
                        continue
                    edges_from_city.setdefault(c_u, []).append({
                        "train": tid,
                        "from": u,
                        "to": v,
                        "to_city": c_v,
                        "dep": dep_s,
                        "arr": arr_s,
                        "dep_min": dep_min,
                        "arr_min": arr_min,
                        "seat": seat,
                        "family_cents": leg_family_cents(adult_c),
                    })

    best_key: tuple[int, int, int] | None = None
    best_legs: list[dict[str, Any]] | None = None

    def dfs(cur_city: str, cur_st: str | None, cur_arr: int | None,
            visited: set[str], legs: list[dict[str, Any]], total_c: int):
        nonlocal best_key, best_legs
        if cur_city == dest_city:
            key = (total_c, cur_arr, len(legs) - 1)
            if best_key is None or key < best_key:
                best_key = key
                best_legs = list(legs)
            return
        if len(legs) >= 3:
            return
        for e in edges_from_city.get(cur_city, []):
            if e["to_city"] in visited:
                continue
            if cur_st is not None:
                if cur_st == e["from"]:
                    need = same_min
                elif ignore_cross_station:
                    need = same_min
                else:
                    need = cross_min.get((cur_st, e["from"]))
                    if need is None:
                        continue
                if e["dep_min"] - cur_arr < need:
                    continue
            visited.add(e["to_city"])
            legs.append(e)
            dfs(e["to_city"], e["to"], e["arr_min"], visited, legs, total_c + e["family_cents"])
            legs.pop()
            visited.remove(e["to_city"])

    dfs(origin_city, None, None, {origin_city}, [], 0)
    assert best_key is not None and best_legs is not None, "no valid itinerary found"

    out_lines = [f"购票说明：{ticket_desc}"]
    for idx, lg in enumerate(best_legs, 1):
        out_lines.append(
            f"段{idx}：{lg['train']} | {lg['from']} {lg['dep']} -> {lg['to']} {lg['arr']} | {lg['seat']}"
        )
    out_lines.append(f"总票价：{best_key[0] / 100:.2f}")
    (workdir / "行程.txt").write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
