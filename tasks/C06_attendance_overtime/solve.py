"""Reference solution for C06: reads only files inside workdir (no gen imports)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.xlsx import C, Sheet, write_xlsx

FIRST_DAY = dt.date(2026, 10, 1)
LAST_DAY = dt.date(2026, 10, 31)
DATE_RE = re.compile(r"\b(2026-\d{2}-\d{2})\b")
TS_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?")


def _parse_ts(raw: str) -> dt.datetime:
    m = TS_RE.search(raw.strip())
    if not m:
        raise ValueError(f"Unparseable timestamp: {raw!r}")
    y, mo, d, hh, mm, ss = (int(x) if x is not None else 0 for x in m.groups())
    return dt.datetime(y, mo, d, hh, mm, ss)


def _parse_date(raw: str) -> dt.date:
    m = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", raw.strip())
    if not m:
        raise ValueError(f"Unparseable date: {raw!r}")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _read_calendar(workdir: Path) -> tuple[set[dt.date], set[dt.date], set[dt.date]]:
    text = (workdir / "公司行事历.txt").read_text(encoding="utf-8")
    holidays: set[dt.date] = set()
    makeup: set[dt.date] = set()
    extra_rest: set[dt.date] = set()
    section = None
    for line in text.splitlines():
        s = line.strip()
        if "法定节假日" in s and s.startswith("一"):
            section = "holiday"
            continue
        if "调休上班日" in s and s.startswith("二"):
            section = "makeup"
            continue
        if "调休休息日" in s and s.startswith("三"):
            section = "extra_rest"
            continue
        if s.startswith("四"):
            section = None
            continue
        if section:
            for m in DATE_RE.finditer(s):
                d = dt.date.fromisoformat(m.group(1))
                if section == "holiday":
                    holidays.add(d)
                elif section == "makeup":
                    makeup.add(d)
                elif section == "extra_rest":
                    extra_rest.add(d)
    return holidays, makeup, extra_rest


def _read_schedule(workdir: Path) -> list[dict]:
    emps: list[dict] = []
    with (workdir / "排班表.csv").open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            emps.append({
                "emp_id": row["工号"].strip(),
                "name": row["姓名"].strip(),
                "shift_type": row["班次类型"].strip(),
                "rate": Decimal(row["小时工资基数"].strip()),
            })
    return emps


def _read_punches(workdir: Path) -> list[tuple[str, dt.datetime]]:
    raw = (workdir / "考勤打卡.csv").read_bytes()
    try:
        text = raw.decode("gbk")
    except UnicodeDecodeError:
        text = raw.decode("utf-8-sig")
    seen: set[tuple[str, dt.datetime]] = set()
    out: list[tuple[str, dt.datetime]] = []
    rdr = csv.DictReader(io.StringIO(text))
    for row in rdr:
        emp_id = row["工号"].strip()
        ts = _parse_ts(row["打卡时间"])
        key = (emp_id, ts)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _read_cards(workdir: Path, include_rejected: bool) -> list[tuple[str, dt.date, dt.datetime]]:
    out: list[tuple[str, dt.date, dt.datetime]] = []
    with (workdir / "补卡审批.csv").open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            status = row["审批状态"].strip()
            if not include_rejected and status != "已通过":
                continue
            out.append((
                row["工号"].strip(),
                _parse_date(row["班次日期"]),
                _parse_ts(row["补卡时间"]),
            ))
    return out


def _overlap_sec(a0: dt.datetime, a1: dt.datetime, b0: dt.datetime, b1: dt.datetime) -> int:
    lo = max(a0, b0)
    hi = min(a1, b1)
    return max(0, int((hi - lo).total_seconds()))


def _quantize_hours(valid_sec: int, wrong_rounding: bool) -> Decimal:
    if wrong_rounding:
        if valid_sec <= 0:
            return Decimal("0.0")
        return (Decimal(valid_sec) / Decimal(3600)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if valid_sec < 3600:
        return Decimal("0.0")
    return Decimal(valid_sec // 1800) * Decimal("0.5")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_makeup_workday: bool = False,
    ignore_night_shift: bool = False,
    include_rejected_card: bool = False,
    wrong_rounding_threshold: bool = False,
    ignore_lunch_deduct: bool = False,
    split_night_midnight: bool = False,
    modify_source: bool = False,
) -> None:
    holidays, makeup, extra_rest = _read_calendar(workdir)
    emps = _read_schedule(workdir)
    emp_map = {e["emp_id"]: e for e in emps}
    punches = _read_punches(workdir)
    cards = _read_cards(workdir, include_rejected=include_rejected_card)

    def day_type(d: dt.date) -> str:
        if d in holidays:
            return "holiday"
        if not ignore_makeup_workday and d in makeup:
            return "workday"
        if (not ignore_makeup_workday and d in extra_rest) or d.weekday() >= 5:
            return "rest"
        return "workday"

    # Bucket timestamps into (emp_id, shift_date) -> set of datetimes
    buckets: dict[tuple[str, dt.date], set[dt.datetime]] = defaultdict(set)
    for emp_id, ts in punches:
        emp = emp_map.get(emp_id)
        if emp is None:
            continue
        if emp["shift_type"] == "夜班" and not ignore_night_shift:
            if ts.hour >= 18:
                sdate = ts.date()
            elif ts.hour < 14 or (ts.hour == 14 and ts.minute == 0 and ts.second == 0):
                sdate = ts.date() - dt.timedelta(days=1)
            else:
                continue
        else:
            sdate = ts.date()
        buckets[(emp_id, sdate)].add(ts)

    for emp_id, sdate, ts in cards:
        if emp_id not in emp_map:
            continue
        target_date = ts.date() if (ignore_night_shift and emp_map[emp_id]["shift_type"] == "夜班") else sdate
        buckets[(emp_id, target_date)].add(ts)

    totals: dict[str, dict[str, Decimal]] = {
        e["emp_id"]: {"workday": Decimal("0.0"), "rest": Decimal("0.0"), "holiday": Decimal("0.0")}
        for e in emps
    }

    for (emp_id, sdate), ts_set in buckets.items():
        if not (FIRST_DAY <= sdate <= LAST_DAY):
            continue
        if len(ts_set) < 2:
            continue
        t_in = min(ts_set)
        t_out = max(ts_set)
        if t_out <= t_in:
            continue
        emp = emp_map[emp_id]
        st = emp["shift_type"]
        dk = day_type(sdate)

        # Wrong mode: split cross-midnight night shifts at 00:00 across two calendar day types
        if split_night_midnight and st == "夜班" and t_in.date() < t_out.date():
            mid = dt.datetime(t_out.year, t_out.month, t_out.day, 0, 0, 0)
            dk1 = day_type(sdate)
            dk2 = day_type(t_out.date())
            if dk1 != dk2:
                # Part 1: [t_in, mid] under dk1
                if dk1 in ("rest", "holiday"):
                    totals[emp_id][dk1] += _quantize_hours(int((mid - t_in).total_seconds()), wrong_rounding_threshold)
                # Part 2: [mid, t_out] under dk2
                if dk2 in ("rest", "holiday"):
                    b0 = dt.datetime(t_out.year, t_out.month, t_out.day, 2, 0, 0)
                    b1 = dt.datetime(t_out.year, t_out.month, t_out.day, 3, 0, 0)
                    ded = 0 if ignore_lunch_deduct else _overlap_sec(mid, t_out, b0, b1)
                    totals[emp_id][dk2] += _quantize_hours(max(0, int((t_out - mid).total_seconds()) - ded), wrong_rounding_threshold)
                else:
                    ot_start = dt.datetime(t_out.year, t_out.month, t_out.day, 6, 30, 0)
                    totals[emp_id]["workday"] += _quantize_hours(max(0, int((t_out - ot_start).total_seconds())), wrong_rounding_threshold)
                continue

        if dk == "workday":
            if st == "白班" or ignore_night_shift:
                buf_min = 0 if wrong_rounding_threshold else 30
                ot_start = dt.datetime(sdate.year, sdate.month, sdate.day, 18, buf_min, 0)
            else:
                nxt = sdate + dt.timedelta(days=1)
                buf_min = 0 if wrong_rounding_threshold else 30
                ot_start = dt.datetime(nxt.year, nxt.month, nxt.day, 6, buf_min, 0)
            eff_start = max(t_in, ot_start)
            valid_sec = max(0, int((t_out - eff_start).total_seconds()))
            totals[emp_id]["workday"] += _quantize_hours(valid_sec, wrong_rounding_threshold)
        else:
            total_sec = int((t_out - t_in).total_seconds())
            if ignore_lunch_deduct:
                deduct = 0
            elif st == "白班" or ignore_night_shift:
                b0 = dt.datetime(sdate.year, sdate.month, sdate.day, 12, 0, 0)
                b1 = dt.datetime(sdate.year, sdate.month, sdate.day, 13, 0, 0)
                deduct = _overlap_sec(t_in, t_out, b0, b1)
            else:
                nxt = sdate + dt.timedelta(days=1)
                b0 = dt.datetime(nxt.year, nxt.month, nxt.day, 2, 0, 0)
                b1 = dt.datetime(nxt.year, nxt.month, nxt.day, 3, 0, 0)
                deduct = _overlap_sec(t_in, t_out, b0, b1)
            valid_sec = max(0, total_sec - deduct)
            totals[emp_id][dk] += _quantize_hours(valid_sec, wrong_rounding_threshold)

    header = [
        C("工号", bold=True),
        C("姓名", bold=True),
        C("工作日加班小时", bold=True),
        C("休息日加班小时", bold=True),
        C("节假日加班小时", bold=True),
        C("加班费", bold=True),
    ]
    rows: list[list] = [header]
    for e in sorted(emps, key=lambda x: x["emp_id"]):
        eid = e["emp_id"]
        hw = totals[eid]["workday"]
        hr = totals[eid]["rest"]
        hh = totals[eid]["holiday"]
        weighted = hw * Decimal("1.5") + hr * Decimal("2.0") + hh * Decimal("3.0")
        pay = (e["rate"] * weighted).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        rows.append([
            C(eid, text=True, fmt="@"),
            C(e["name"], text=True),
            C(float(hw), fmt="0.00"),
            C(float(hr), fmt="0.00"),
            C(float(hh), fmt="0.00"),
            C(float(pay), fmt="0.00"),
        ])

    write_xlsx(
        workdir / "加班统计.xlsx",
        [Sheet("加班统计", rows, col_widths={"A": 12, "B": 12, "C": 16, "D": 16, "E": 16, "F": 14})],
    )

    if modify_source:
        # Collateral damage: re-save GBK source CSV as UTF-8 in place
        p = workdir / "考勤打卡.csv"
        p.write_text(p.read_bytes().decode("gbk"), encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
