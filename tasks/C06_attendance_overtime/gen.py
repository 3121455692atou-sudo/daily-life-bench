"""Constructive generator for C06: attendance punch cleaning & overtime pay.

All calendar rules, shifts, punches, and corrections are generated from seed,
and ground truth is computed directly from the true shift model (constructive).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, write

YEAR = 2026
MONTH = 10
FIRST_DAY = dt.date(YEAR, MONTH, 1)
LAST_DAY = dt.date(YEAR, MONTH, 31)

SURNAMES = [
    "陈", "林", "周", "吴", "徐", "孙", "胡", "朱", "高", "何",
    "郭", "马", "罗", "梁", "宋", "郑", "谢", "韩", "唐", "冯",
    "于", "董", "萧", "程", "曹", "袁", "邓", "许", "傅", "沈",
]
GIVEN_NAMES = [
    "明远", "思涵", "佳宁", "子轩", "雨桐", "建华", "晓峰", "文静",
    "俊杰", "欣怡", "海涛", "美玲", "志强", "雅琪", "浩然", "雪梅",
    "伟东", "晨曦", "德明", "芳菲", "国栋", "秀英", "宇航", "清雅",
    "瑞泽", "舒婷", "振宇", "嘉琪", "景辉", "静怡",
]
DAY_DEPTS = ["制造一部", "品控部", "研发部", "供应链部"]
NIGHT_DEPTS = ["制造二部", "设备运维部"]
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


class Employee:
    __slots__ = ("emp_id", "name", "dept", "shift_type", "hourly_rate", "is_zero_ot")

    def __init__(
        self,
        emp_id: str,
        name: str,
        dept: str,
        shift_type: str,
        hourly_rate: Decimal,
        is_zero_ot: bool = False,
    ) -> None:
        self.emp_id = emp_id
        self.name = name
        self.dept = dept
        self.shift_type = shift_type
        self.hourly_rate = hourly_rate
        self.is_zero_ot = is_zero_ot


class CalendarConfig:
    __slots__ = ("holidays", "extra_rest_days", "makeup_workdays")

    def __init__(
        self,
        holidays: frozenset[dt.date],
        extra_rest_days: frozenset[dt.date],
        makeup_workdays: frozenset[dt.date],
    ) -> None:
        self.holidays = holidays
        self.extra_rest_days = extra_rest_days
        self.makeup_workdays = makeup_workdays

    def day_type(self, d: dt.date) -> str:
        """Priority: holiday (3x) > makeup_workday (1.5x) > rest (2x) > workday (1.5x)."""
        if d in self.holidays:
            return "holiday"
        if d in self.makeup_workdays:
            return "workday"
        if d in self.extra_rest_days or d.weekday() >= 5:
            return "rest"
        return "workday"


class TrueShift:
    __slots__ = (
        "emp_id", "shift_type", "shift_date", "t_in", "t_out",
        "valid_ot_hours", "day_kind", "missing_in", "missing_out",
        "approve_in", "approve_out", "extra_mid_punches", "reject_card", "dup_single",
    )

    def __init__(
        self,
        emp_id: str,
        shift_type: str,
        shift_date: dt.date,
        t_in: dt.datetime,
        t_out: dt.datetime | None,
        valid_ot_hours: Decimal,
        day_kind: str,
        missing_in: bool = False,
        missing_out: bool = False,
        approve_in: dt.datetime | None = None,
        approve_out: dt.datetime | None = None,
        extra_mid_punches: list[dt.datetime] | None = None,
        reject_card: tuple[str, dt.datetime, str, str] | None = None,
        dup_single: bool = False,
    ) -> None:
        self.emp_id = emp_id
        self.shift_type = shift_type
        self.shift_date = shift_date
        self.t_in = t_in
        self.t_out = t_out
        self.valid_ot_hours = valid_ot_hours
        self.day_kind = day_kind
        self.missing_in = missing_in
        self.missing_out = missing_out
        self.approve_in = approve_in
        self.approve_out = approve_out
        self.extra_mid_punches = extra_mid_punches
        self.reject_card = reject_card
        self.dup_single = dup_single


def overlap_seconds(a0: dt.datetime, a1: dt.datetime, b0: dt.datetime, b1: dt.datetime) -> int:
    lo = max(a0, b0)
    hi = min(a1, b1)
    return max(0, int((hi - lo).total_seconds()))


def floor_ot_hours(valid_seconds: int) -> Decimal:
    if valid_seconds < 3600:
        return Decimal("0.0")
    half_hours = valid_seconds // 1800
    return Decimal(half_hours) * Decimal("0.5")


def calc_shift_ot(
    shift_type: str,
    shift_date: dt.date,
    day_kind: str,
    t_in: dt.datetime,
    t_out: dt.datetime | None,
) -> Decimal:
    if t_out is None or t_out <= t_in:
        return Decimal("0.0")
    if day_kind == "workday":
        if shift_type == "白班":
            ot_start = dt.datetime(shift_date.year, shift_date.month, shift_date.day, 18, 30, 0)
        else:
            nxt = shift_date + dt.timedelta(days=1)
            ot_start = dt.datetime(nxt.year, nxt.month, nxt.day, 6, 30, 0)
        eff_start = max(t_in, ot_start)
        valid_sec = max(0, int((t_out - eff_start).total_seconds()))
        return floor_ot_hours(valid_sec)

    total_sec = int((t_out - t_in).total_seconds())
    if shift_type == "白班":
        b0 = dt.datetime(shift_date.year, shift_date.month, shift_date.day, 12, 0, 0)
        b1 = dt.datetime(shift_date.year, shift_date.month, shift_date.day, 13, 0, 0)
    else:
        nxt = shift_date + dt.timedelta(days=1)
        b0 = dt.datetime(nxt.year, nxt.month, nxt.day, 2, 0, 0)
        b1 = dt.datetime(nxt.year, nxt.month, nxt.day, 3, 0, 0)
    deduct = overlap_seconds(t_in, t_out, b0, b1)
    return floor_ot_hours(max(0, total_sec - deduct))


def round_half_up_2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _build_calendar(seed: int) -> CalendarConfig:
    r = rng(seed, "calendar")
    # Oct 1 (Thu), Oct 2 (Fri), Oct 3 (Sat) are always statutory holidays (Oct 3 tests statutory > weekend)
    holidays = {dt.date(2026, 10, 1), dt.date(2026, 10, 2), dt.date(2026, 10, 3)}
    # Two weekdays after Oct 4 as company adjusted rest days (e.g. Oct 5, Oct 6, or Oct 6, Oct 7)
    extra_rest_choices = [
        {dt.date(2026, 10, 5), dt.date(2026, 10, 6)},
        {dt.date(2026, 10, 5), dt.date(2026, 10, 6), dt.date(2026, 10, 7)},
        {dt.date(2026, 10, 6), dt.date(2026, 10, 7)},
    ]
    extra_rest = r.choice(extra_rest_choices)
    # Two weekend days (excluding Oct 3 holiday and Oct 31 cross-month night rest day) as makeup workdays
    weekend_pool = [
        dt.date(2026, 10, 10), dt.date(2026, 10, 11),
        dt.date(2026, 10, 17), dt.date(2026, 10, 18),
        dt.date(2026, 10, 24), dt.date(2026, 10, 25),
    ]
    makeup = set(sorted(r.sample(weekend_pool, 2)))
    return CalendarConfig(
        holidays=frozenset(holidays),
        extra_rest_days=frozenset(extra_rest),
        makeup_workdays=frozenset(makeup),
    )


def _build_employees(seed: int) -> list[Employee]:
    r = rng(seed, "employees")
    prefix = (seed % 5) + 1  # 00101.., 00201.., etc.
    emps: list[Employee] = []
    # Odd-hundredth rates guarantee ROUND_HALF_UP vs banker's rounding matters on x.5 weighted hours
    odd_rates = [
        Decimal("43.23"), Decimal("51.67"), Decimal("38.95"), Decimal("62.41"),
        Decimal("47.83"), Decimal("55.27"), Decimal("41.15"), Decimal("68.39"),
        Decimal("49.71"), Decimal("58.45"), Decimal("44.63"), Decimal("53.19"),
    ]
    r.shuffle(odd_rates)
    surnames = r.sample(SURNAMES, 12)
    givens = r.sample(GIVEN_NAMES, 12)
    for i in range(12):
        emp_id = f"00{prefix}{i + 1:02d}"
        name = surnames[i] + givens[i]
        if i < 8:
            shift_type = "白班"
            dept = DAY_DEPTS[i % len(DAY_DEPTS)]
            is_zero = (i == 7)  # 8th employee has 0 valid overtime
        else:
            shift_type = "夜班"
            dept = NIGHT_DEPTS[(i - 8) % len(NIGHT_DEPTS)]
            is_zero = False
        # Slightly vary integer part by seed while keeping odd hundredths
        bump = Decimal(r.randint(-3, 6))
        rate = odd_rates[i] + bump
        emps.append(Employee(emp_id, name, dept, shift_type, rate, is_zero))
    return emps


def _dt(d: dt.date, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day, hh, mm, ss)


def _sec(r) -> int:
    """Return 0 roughly 40% of the time so no-second date formats appear naturally."""
    return 0 if r.random() < 0.4 else r.randint(5, 50)


def _generate_model(seed: int) -> tuple[CalendarConfig, list[Employee], list[TrueShift]]:
    cal = _build_calendar(seed)
    emps = _build_employees(seed)
    r = rng(seed, "shifts")

    all_oct_days = [FIRST_DAY + dt.timedelta(days=i) for i in range(31)]
    workdays = [d for d in all_oct_days if cal.day_type(d) == "workday"]
    normal_workdays = [d for d in workdays if d not in cal.makeup_workdays]
    makeup_days = sorted(cal.makeup_workdays)
    rest_days = [d for d in all_oct_days if cal.day_type(d) == "rest"]
    extra_rest_list = sorted(cal.extra_rest_days)
    weekend_rest_days = [d for d in rest_days if d not in cal.extra_rest_days and d != LAST_DAY]
    holiday_days = sorted(cal.holidays)

    shifts: list[TrueShift] = []

    def add_shift(
        emp: Employee,
        d: dt.date,
        t_in: dt.datetime,
        t_out: dt.datetime | None,
        *,
        missing_in: bool = False,
        missing_out: bool = False,
        approve_in: dt.datetime | None = None,
        approve_out: dt.datetime | None = None,
        extra_mid: list[dt.datetime] | None = None,
        reject_card: tuple[str, dt.datetime, str, str] | None = None,
        dup_single: bool = False,
    ) -> None:
        dk = cal.day_type(d) if FIRST_DAY <= d <= LAST_DAY else "workday"
        ot = calc_shift_ot(emp.shift_type, d, dk, t_in, t_out) if FIRST_DAY <= d <= LAST_DAY else Decimal("0.0")
        shifts.append(TrueShift(
            emp_id=emp.emp_id,
            shift_type=emp.shift_type,
            shift_date=d,
            t_in=t_in,
            t_out=t_out,
            valid_ot_hours=ot,
            day_kind=dk,
            missing_in=missing_in,
            missing_out=missing_out,
            approve_in=approve_in,
            approve_out=approve_out,
            extra_mid_punches=extra_mid,
            reject_card=reject_card,
            dup_single=dup_single,
        ))

    day_emps = [e for e in emps if e.shift_type == "白班"]
    night_emps = [e for e in emps if e.shift_type == "夜班"]

    # Track special scenarios per employee so every trap is guaranteed to fire cleanly
    for idx, emp in enumerate(day_emps):
        # 1. All workdays (normal + makeup): every day employee attends all workdays
        ot_workdays = set()
        short_stay_days = set()
        buffer_stay_days = set()
        if not emp.is_zero_ot:
            # Pick 3-5 normal workdays for valid OT, 1-2 for short stay (<1h after 18:30), 1-2 for buffer (18:10-18:25)
            cand = list(normal_workdays)
            r.shuffle(cand)
            n_ot = r.randint(3, 5)
            ot_workdays = set(cand[:n_ot])
            short_stay_days = set(cand[n_ot:n_ot + 2])
            buffer_stay_days = set(cand[n_ot + 2:n_ot + 4])
            # Also put valid OT on one makeup workday for even-index day employees;
            # and normal workday attendance (no OT) on the other makeup workday!
            if idx % 2 == 0:
                ot_workdays.add(makeup_days[0])
            else:
                ot_workdays.add(makeup_days[1])
        else:
            # Zero-OT employee: only short stays (<1h after 18:30) and buffer stays, plus a rejected card!
            cand = list(normal_workdays)
            r.shuffle(cand)
            short_stay_days = set(cand[:2])
            buffer_stay_days = set(cand[2:4])

        # Choose one OT workday for approved missing clock-out (for first 4 day emps)
        approved_wd = sorted(ot_workdays)[0] if (not emp.is_zero_ot and idx < 4) else None
        # Choose one normal non-OT workday for a rejected clock-out card
        non_ot_normal = [d for d in normal_workdays if d not in ot_workdays and d not in short_stay_days]
        rejected_wd = non_ot_normal[idx % len(non_ot_normal)]
        # Choose one normal non-OT workday for missing clock-out + rejected card + duplicated single punch (idx in {1, 7})
        single_missing_wd = non_ot_normal[(idx + 3) % len(non_ot_normal)] if idx in (1, 7) else None

        for d in workdays:
            in_min = r.randint(40, 56)
            t_in = _dt(d, 8, in_min, _sec(r))
            mids: list[dt.datetime] = []
            if r.random() < 0.25:
                # Double tap at gate
                mids.append(t_in + dt.timedelta(seconds=r.randint(15, 55)))
            if r.random() < 0.30:
                # Lunch gate taps
                mids.append(_dt(d, 12, r.randint(3, 12), _sec(r)))
                mids.append(_dt(d, 12, r.randint(48, 57), _sec(r)))

            if d == single_missing_wd:
                # Forgot to punch out, submitted a correction that got rejected, and raw punch duplicated
                rej_t = _dt(d, 21, r.randint(10, 25), 0)
                add_shift(
                    emp, d, t_in, None,
                    missing_out=True,
                    reject_card=("下班补卡", rej_t, "已驳回", "考勤机无晚间记录，驳回"),
                    dup_single=True,
                )
            elif d in ot_workdays:
                # Valid OT: 1.0h (19:42-19:49), 1.5h (20:12-20:19), 2.0h (20:45-20:52), 2.5h (21:15-21:22)
                slot = r.choice([(19, 45), (20, 15), (20, 48), (21, 18)])
                if d == approved_wd:
                    t_out = _dt(d, slot[0], slot[1] + r.randint(-3, 4), 0)
                    # Employee went out at 18:05 for dinner, forgot to punch when leaving at t_out, approved card fixes it
                    mids.append(_dt(d, 18, r.randint(4, 10), _sec(r)))
                    add_shift(
                        emp, d, t_in, t_out,
                        missing_out=True,
                        approve_out=t_out,
                        extra_mid=mids,
                    )
                else:
                    t_out = _dt(d, slot[0], slot[1] + r.randint(-3, 4), _sec(r))
                    if r.random() < 0.3:
                        mids.append(t_out - dt.timedelta(seconds=r.randint(18, 50)))
                    add_shift(emp, d, t_in, t_out, extra_mid=mids)
            elif d in short_stay_days:
                # 19:08 - 19:22 -> 38 to 52 min after 18:30 -> < 1.0h -> 0h!
                t_out = _dt(d, 19, r.randint(8, 22), _sec(r))
                add_shift(emp, d, t_in, t_out, extra_mid=mids)
            elif d in buffer_stay_days:
                # 18:10 - 18:24 -> inside dinner buffer -> 0h
                t_out = _dt(d, 18, r.randint(10, 24), _sec(r))
                add_shift(emp, d, t_in, t_out, extra_mid=mids)
            elif d == rejected_wd:
                t_out = _dt(d, 18, r.randint(5, 16), _sec(r))
                rej_status = r.choice(["已驳回", "审批中", "已撤回"])
                rej_note = {
                    "已驳回": "未提交加班申请单",
                    "审批中": "待部门经理复核",
                    "已撤回": "员工自行撤回",
                }[rej_status]
                rej_t = _dt(d, 21, r.randint(10, 45), 0)
                add_shift(
                    emp, d, t_in, t_out,
                    extra_mid=mids,
                    reject_card=("下班补卡", rej_t, rej_status, rej_note),
                )
            else:
                t_out = _dt(d, 18, r.randint(2, 18), _sec(r))
                add_shift(emp, d, t_in, t_out, extra_mid=mids)

        if emp.is_zero_ot:
            continue

        # 2. Rest-day overtime for day employees (cover full day, partial lunch, morning-only, weekday company rest, <1h)
        # Every non-zero day employee gets 2-3 rest-day shifts
        rest_plan: list[tuple[dt.date, str]] = []
        if idx == 0:
            # Company weekday rest day (full day) + weekend partial lunch overlap (12:20-16:10 -> 3h10m -> 3.0h)
            rest_plan.append((extra_rest_list[0], "full"))
            rest_plan.append((weekend_rest_days[0], "partial_lunch_start"))
        elif idx == 1:
            # Company weekday rest day (partial lunch end: 09:10-12:35 -> 2h50m -> 2.5h) + weekend approved missing_in
            rest_plan.append((extra_rest_list[1], "partial_lunch_end"))
            rest_plan.append((weekend_rest_days[1], "full_approve_in"))
        elif idx == 2:
            # Morning only (no lunch overlap: 09:05-11:45 -> 2.5h) + short <1h after lunch deduct (11:35-13:20 -> 45m -> 0h)
            rest_plan.append((weekend_rest_days[0], "morning_only"))
            rest_plan.append((weekend_rest_days[2 % len(weekend_rest_days)], "short_across_lunch"))
            rest_plan.append((extra_rest_list[0], "full"))
        elif idx == 3:
            # Weekend full day + weekend rejected extra stay
            rest_plan.append((weekend_rest_days[1], "full_with_reject"))
            rest_plan.append((extra_rest_list[1], "partial_lunch_start"))
        else:
            picked_rest = r.sample(rest_days[:-1], 2)  # avoid duplicating
            rest_plan.append((picked_rest[0], "full"))
            rest_plan.append((picked_rest[1], r.choice(["morning_only", "partial_lunch_start", "partial_lunch_end"])))

        for rd, mode in rest_plan:
            if mode == "full":
                # Net 7h38m - 7h52m -> safely 7.5h
                t_in = _dt(rd, 9, r.randint(2, 8), _sec(r))
                t_out = _dt(rd, 17, r.randint(46, 54), _sec(r))
                add_shift(emp, rd, t_in, t_out, extra_mid=[_dt(rd, 12, 8, 12)])
            elif mode == "full_approve_in":
                # Forgot morning punch on rest day; approved clock-in restores 09:05! Net 7h40m -> 7.5h
                t_in = _dt(rd, 9, 5, 0)
                t_out = _dt(rd, 17, 45, 20)
                add_shift(emp, rd, t_in, t_out, missing_in=True, approve_in=t_in)
            elif mode == "full_with_reject":
                t_in = _dt(rd, 9, 10, 15)
                t_out = _dt(rd, 15, 20, 30)  # net 5h10m -> 5.0h
                add_shift(
                    emp, rd, t_in, t_out,
                    reject_card=("下班补卡", _dt(rd, 18, 30, 0), "审批中", "待审批"),
                )
            elif mode == "partial_lunch_start":
                # 12:18 - 16:10 -> raw 3h52m, overlap [12:18, 13:00]=42m, net 3h10m -> 3.0h
                # Naive full-1h deduct -> 2h52m -> 2.5h! No deduct -> 3h52m -> 3.5h!
                t_in = _dt(rd, 12, 18, 0)
                t_out = _dt(rd, 16, 10, 0)
                add_shift(emp, rd, t_in, t_out)
            elif mode == "partial_lunch_end":
                # 09:10 - 12:36 -> raw 3h26m, overlap [12:00, 12:36]=36m, net 2h50m -> 2.5h
                # Naive full-1h deduct -> 2h26m -> 2.0h! No deduct -> 3h26m -> 3.0h!
                t_in = _dt(rd, 9, 10, 0)
                t_out = _dt(rd, 12, 36, 0)
                add_shift(emp, rd, t_in, t_out)
            elif mode == "morning_only":
                t_in = _dt(rd, 9, 5, 10)
                t_out = _dt(rd, 11, 48, 25)  # 2h43m -> 2.5h, zero lunch overlap
                add_shift(emp, rd, t_in, t_out)
            elif mode == "short_across_lunch":
                # 11:38 - 13:20 -> raw 1h42m, overlap 1h, net 42m < 1.0h -> 0.0h!
                t_in = _dt(rd, 11, 38, 0)
                t_out = _dt(rd, 13, 20, 0)
                add_shift(emp, rd, t_in, t_out)

        # 3. Statutory holiday overtime for selected day employees (including Oct 3 Saturday!)
        if idx in (0, 2, 4, 5):
            hd = holiday_days[idx % len(holiday_days)]
            if idx == 2:
                hd = dt.date(2026, 10, 3)  # Guaranteed Saturday statutory holiday (3x, not 2x!)
            # Net 6h38m - 6h52m -> safely 6.5h
            t_in = _dt(hd, 9, r.randint(2, 8), _sec(r))
            t_out = _dt(hd, 16, r.randint(46, 54), _sec(r))
            add_shift(emp, hd, t_in, t_out)

    # ---- Night shift employees (4 employees)
    for nidx, emp in enumerate(night_emps):
        # Cross-month decoy: 2026-09-30 night shift ending 2026-10-01 07:45 (EXCLUDED from Oct!)
        if nidx in (0, 1):
            d_sep = dt.date(2026, 9, 30)
            add_shift(
                emp, d_sep,
                _dt(d_sep, 21, 50 + nidx, 12),
                _dt(dt.date(2026, 10, 1), 7, 45 + nidx * 5, 18),
            )

        # Cross-month INCLUDED shift: 2026-10-31 (Sat, rest day 2x) ending 2026-11-01 07:45!
        # Raw 9h53m, minus 1h night meal break = 8h53m -> safely 8.5h
        if nidx in (0, 2):
            d_end = dt.date(2026, 10, 31)
            add_shift(
                emp, d_end,
                _dt(d_end, 21, 52, 10),
                _dt(dt.date(2026, 11, 1), 7, 45, 20),
            )

        # Statutory holiday night shift crossing into rest day: 2026-10-03 (Sat, 3x) -> 2026-10-04 (Sun, 2x)
        if nidx in (0, 1, 3):
            d_hol = dt.date(2026, 10, 3) if nidx in (0, 1) else dt.date(2026, 10, 2)
            nxt = d_hol + dt.timedelta(days=1)
            if nidx == 1:
                # Partial night meal break overlap: 22:08 -> 02:38 (4h30m - 38m = 3h52m -> 3.5h)
                add_shift(emp, d_hol, _dt(d_hol, 22, 8, 0), _dt(nxt, 2, 38, 0))
            else:
                # 21:52 -> 06:40: raw 8h48m - 1h = 7h48m -> safely 7.5h
                add_shift(
                    emp, d_hol,
                    _dt(d_hol, 21, 52, 15),
                    _dt(nxt, 6, 40, 20),
                    extra_mid=[_dt(nxt, 2, 10, 5)],
                )

        # Rest-day night shift crossing into a Monday workday (e.g. Sun rest -> Mon workday)
        sunday_rest = next(
            d for d in weekend_rest_days
            if d.weekday() == 6 and cal.day_type(d + dt.timedelta(days=1)) == "workday"
        )
        if nidx in (1, 2, 3):
            nxt = sunday_rest + dt.timedelta(days=1)
            # 21:54 -> 06:42: raw 8h48m - 1h = 7h48m -> safely 7.5h
            add_shift(
                emp, sunday_rest,
                _dt(sunday_rest, 21, 54, 20),
                _dt(nxt, 6, 42, 10),
            )

        # Workday night shifts (normal + makeup workdays)
        cand_nw = list(normal_workdays)
        r.shuffle(cand_nw)
        ot_nwd = set(cand_nw[:3])
        short_nwd = set(cand_nw[3:5])
        # Guarantee one makeup workday has night shift OT!
        ot_nwd.add(makeup_days[nidx % len(makeup_days)])
        approve_nwd = sorted(ot_nwd)[0]
        reject_nwd = cand_nw[5]

        for d in workdays:
            nxt = d + dt.timedelta(days=1)
            t_in = _dt(d, 21, r.randint(44, 56), _sec(r))
            mids = []
            if r.random() < 0.25:
                mids.append(_dt(nxt, 2, r.randint(5, 15), _sec(r)))

            if d in ot_nwd:
                slot = r.choice([(7, 45), (8, 15), (8, 48), (9, 18)])
                if d == approve_nwd:
                    t_out = _dt(nxt, slot[0], slot[1] + r.randint(-3, 4), 0)
                    # Forgot morning clock-out; approved 下班补卡 for shift_date=d with next-morning timestamp!
                    add_shift(
                        emp, d, t_in, t_out,
                        missing_out=True,
                        approve_out=t_out,
                        extra_mid=mids,
                    )
                else:
                    t_out = _dt(nxt, slot[0], slot[1] + r.randint(-3, 4), _sec(r))
                    add_shift(emp, d, t_in, t_out, extra_mid=mids)
            elif d in short_nwd:
                # Next morning 07:08 - 07:22 -> 38-52 min after 06:30 -> < 1.0h -> 0h!
                t_out = _dt(nxt, 7, r.randint(8, 22), _sec(r))
                add_shift(emp, d, t_in, t_out, extra_mid=mids)
            elif d == reject_nwd:
                t_out = _dt(nxt, 6, r.randint(5, 18), _sec(r))
                add_shift(
                    emp, d, t_in, t_out,
                    extra_mid=mids,
                    reject_card=("下班补卡", _dt(nxt, 9, 15, 0), "已驳回", "监控核实已于06时离岗"),
                )
            else:
                t_out = _dt(nxt, 6, r.randint(4, 22), _sec(r))
                add_shift(emp, d, t_in, t_out, extra_mid=mids)

    return cal, emps, shifts


def truth(seed: int) -> list[dict]:
    """Constructive ground truth directly from generated TrueShift records."""
    _, emps, shifts = _generate_model(seed)
    acc: dict[str, dict[str, Decimal]] = {
        e.emp_id: {
            "workday": Decimal("0.0"),
            "rest": Decimal("0.0"),
            "holiday": Decimal("0.0"),
        }
        for e in emps
    }
    for s in shifts:
        if not (FIRST_DAY <= s.shift_date <= LAST_DAY):
            continue
        acc[s.emp_id][s.day_kind] += s.valid_ot_hours

    rows: list[dict] = []
    for e in sorted(emps, key=lambda x: x.emp_id):
        h_w = acc[e.emp_id]["workday"]
        h_r = acc[e.emp_id]["rest"]
        h_h = acc[e.emp_id]["holiday"]
        weighted = h_w * Decimal("1.5") + h_r * Decimal("2.0") + h_h * Decimal("3.0")
        pay = round_half_up_2(e.hourly_rate * weighted)
        rows.append({
            "emp_id": e.emp_id,
            "name": e.name,
            "workday_hours": h_w,
            "rest_hours": h_r,
            "holiday_hours": h_h,
            "pay": pay,
        })
    return rows


def _fmt_ts(r, ts: dt.datetime) -> str:
    """Emit mixed realistic datetime formats; only drop seconds when ts.second == 0."""
    choices = ["iso_sec", "slash_sec"]
    if ts.second == 0:
        choices.extend(["slash_nosec", "dash_nosec", "slash_nosec"])
    fmt = r.choice(choices)
    if fmt == "iso_sec":
        s = ts.strftime("%Y-%m-%d %H:%M:%S")
    elif fmt == "slash_sec":
        s = f"{ts.year}/{ts.month}/{ts.day} {ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"
    elif fmt == "slash_nosec":
        s = f"{ts.year}/{ts.month}/{ts.day} {ts.hour}:{ts.minute:02d}"
    else:
        s = f"{ts.year}-{ts.month}-{ts.day} {ts.hour}:{ts.minute:02d}"
    if r.random() < 0.08:
        s = f" {s} "
    return s


def _fmt_date_cn(d: dt.date) -> str:
    return f"{d.isoformat()}（{WEEKDAY_CN[d.weekday()]}）"


def render(workdir: Path, seed: int) -> None:
    cal, emps, shifts = _generate_model(seed)
    r = rng(seed, "render")
    emp_by_id = {e.emp_id: e for e in emps}

    # 1. 排班表.csv (UTF-8)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["工号", "姓名", "部门", "班次类型", "标准上班时间", "标准下班时间", "小时工资基数"])
    for e in emps:
        if e.shift_type == "白班":
            st, et = "09:00", "18:00"
        else:
            st, et = "22:00", "次日06:00"
        w.writerow([e.emp_id, e.name, e.dept, e.shift_type, st, et, f"{e.hourly_rate:.2f}"])
    write(workdir / "排班表.csv", buf.getvalue(), encoding="utf-8")

    # 2. 考勤打卡.csv (GBK!) & 3. 补卡审批.csv (UTF-8)
    punch_rows: list[tuple[dt.datetime, list[str]]] = []
    card_rows: list[list[str]] = []
    card_seq = 1
    machines = ["KQ-01", "KQ-02"]
    methods = ["人脸识别", "工牌刷卡", "指纹打卡"]

    for s in shifts:
        emp = emp_by_id[s.emp_id]
        raw_ts: list[dt.datetime] = []
        if not s.missing_in:
            raw_ts.append(s.t_in)
        if s.t_out is not None and not s.missing_out:
            raw_ts.append(s.t_out)
        if s.extra_mid_punches:
            raw_ts.extend(s.extra_mid_punches)

        for ts in raw_ts:
            # Make ~35% of non-critical punches have second=0 so slash_nosec appears frequently
            row = [emp.emp_id, emp.name, _fmt_ts(r, ts), r.choice(machines), r.choice(methods)]
            punch_rows.append((ts, row))
            if s.dup_single or r.random() < 0.14:
                # Exact duplicate exported row (or same timestamp formatted differently)
                if r.random() < 0.65:
                    punch_rows.append((ts, list(row)))
                else:
                    row2 = [emp.emp_id, emp.name, _fmt_ts(r, ts), row[3], row[4]]
                    punch_rows.append((ts, row2))

        if s.approve_in is not None:
            card_rows.append([
                f"BK202610-{card_seq:03d}", emp.emp_id, emp.name,
                s.shift_date.isoformat(), "上班补卡", _fmt_ts(r, s.approve_in).strip(),
                "已通过", "忘打卡，主管核实属实",
            ])
            card_seq += 1
        if s.approve_out is not None:
            card_rows.append([
                f"BK202610-{card_seq:03d}", emp.emp_id, emp.name,
                s.shift_date.isoformat(), "下班补卡", _fmt_ts(r, s.approve_out).strip(),
                "已通过", "加班后漏打卡，已核实门禁记录",
            ])
            card_seq += 1
        if s.reject_card is not None:
            kind, rts, status, note = s.reject_card
            card_rows.append([
                f"BK202610-{card_seq:03d}", emp.emp_id, emp.name,
                s.shift_date.isoformat(), kind, _fmt_ts(r, rts).strip(),
                status, note,
            ])
            card_seq += 1

    # Partition by machine and partially shuffle to mimic concatenated raw attendance machine exports
    m1 = [row for _, row in sorted((x for x in punch_rows if x[1][3] == "KQ-01"), key=lambda x: x[0])]
    m2 = [row for _, row in sorted((x for x in punch_rows if x[1][3] == "KQ-02"), key=lambda x: x[0])]
    # Append a duplicated mid-month chunk at the end (classic operator double-export mistake)
    dup_chunk = m1[len(m1) // 3: len(m1) // 3 + 25]
    final_punches = m1 + m2 + dup_chunk

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["工号", "姓名", "打卡时间", "考勤机编号", "打卡方式"])
    w.writerows(final_punches)
    write(workdir / "考勤打卡.csv", buf.getvalue().encode("gbk"))

    # Shuffle approval rows slightly
    r.shuffle(card_rows)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["审批单号", "工号", "姓名", "班次日期", "补卡类型", "补卡时间", "审批状态", "审批备注"])
    w.writerows(card_rows)
    write(workdir / "补卡审批.csv", buf.getvalue(), encoding="utf-8")

    # 4. 公司行事历.txt (UTF-8)
    hol_lines = "\n".join(f"- {_fmt_date_cn(d)}" for d in sorted(cal.holidays))
    makeup_lines = "\n".join(f"- {_fmt_date_cn(d)}" for d in sorted(cal.makeup_workdays))
    rest_lines = "\n".join(f"- {_fmt_date_cn(d)}" for d in sorted(cal.extra_rest_days))
    cal_text = (
        "星澜精密科技有限公司 2026年10月考勤行事历\n"
        "==========================================\n"
        "核算周期：2026-10-01 至 2026-10-31（以下日期类型均以本行事历为准，不参考外部日历）\n\n"
        "一、法定节假日（加班按 3.0 倍计薪）\n"
        f"{hol_lines}\n\n"
        "二、调休上班日（周末调休补班，视同普通工作日，仅计延时加班，按 1.5 倍计薪）\n"
        f"{makeup_lines}\n\n"
        "三、公司调休休息日（工作日调休放假，按休息日 2.0 倍计薪）\n"
        f"{rest_lines}\n\n"
        "四、其余日期说明\n"
        "- 除上述一、二、三项已明确列出的日期外，2026年10月内其余周六、周日均为正常休息日（2.0 倍）；\n"
        "- 其余周一至周五均为普通工作日（1.5 倍）。\n"
        "- 优先级：法定节假日（3倍） > 调休上班日（按普通工作日，1.5倍） > 休息日（2倍） > 普通工作日（1.5倍）。\n"
    )
    write(workdir / "公司行事历.txt", cal_text, encoding="utf-8")

    # 5. 加班规则.md (UTF-8)
    write(workdir / "加班规则.md", RULES_MD, encoding="utf-8")


RULES_MD = """# 星澜精密科技有限公司 · 加班核算管理办法（2026年修订版）

本办法为公司月度加班小时与加班费核算的唯一标准口径。

## 一、核算周期与班次归属

1. **核算范围**：仅统计**班次归属日期**在 `2026-10-01` 至 `2026-10-31`（含首尾）内的班次。
2. **白班（标准出勤 09:00–18:00）**：
   - 班次归属日期为打卡所在自然日（当日 `00:00:00` 至 `23:59:59`）。
3. **夜班（标准出勤 22:00–次日 06:00）**：
   - 班次归属日期为**班次开始日期（即晚间上班当天）**。
   - 每个夜班归属日 `D` 对应的打卡窗口为：**`D` 日 `18:00:00` 至 `D+1` 日 `14:00:00`（含）**。
   - 落在该窗口内的原始打卡记录均归属于班次日期 `D`；`补卡审批.csv` 中的记录按其 `班次日期` 列直接归属对应班次。
   - **跨月示例**：`2026-09-30 21:50` 上班、`2026-10-01 07:45` 下班的记录均落在 `2026-09-30` 的夜班窗口内，归属 9 月，**不计入** 10 月；`2026-10-31 21:52` 上班、`2026-11-01 07:45` 下班的记录归属 `2026-10-31`，**计入** 10 月。
   - **跨日类型判定（重要）**：夜班虽跨越零点，但**整个班次统一按“班次归属日 `D`”的日类型计薪，不按零点分段拆分**。
     - 例如：`2026-10-03` 为法定节假日（3倍），`2026-10-04` 为休息日（2倍）。夜班员工 `10-03 21:50` 上班至 `10-04 06:45` 下班，整班次均归属 `2026-10-03`，按**法定节假日（3.0 倍）**计算。

## 二、日类型判定优先级

严格按照《公司行事历.txt》判定班次归属日 `D` 的日类型，优先级从高到低为：

1. **法定节假日（3.0 倍）**：行事历中列明的法定节假日（即使该日为周六或周日，也按法定节假日 3.0 倍计）。
2. **调休上班日（按普通工作日，1.5 倍）**：行事历中列明的周末调休补班日，视同普通工作日（有标准班次，仅计延时加班，按 1.5 倍计）。
3. **休息日（2.0 倍）**：行事历中列明的公司调休休息日，以及除前两类外的周六、周日。
4. **普通工作日（1.5 倍）**：除前三类外的周一至周五。

## 三、原始打卡清洗与补卡合并

1. `考勤打卡.csv` 为 **GBK** 编码；时间字段可能包含 `YYYY-MM-DD HH:MM:SS`、`YYYY/M/D H:MM` 等格式及前后空格，未包含秒数时视为 `00` 秒。
2. 先按 `(工号, 解析后的精确打卡时间)` 对重复导出的记录去重。
3. 读取 `补卡审批.csv`，**仅 `审批状态` 为 `已通过` 的记录有效**；`已驳回`、`审批中`、`已撤回` 等一律不采纳。
4. 将清洗后的原始打卡按班次窗口归入 `(工号, 班次归属日)`，再将对应 `班次日期` 的已通过补卡时间合并进去。
5. 同一 `(工号, 班次归属日)` 内，取**最早时间**作为上班卡 `t_in`，**最晚时间**作为下班卡 `t_out`（中途外出、门禁误触等中间打卡自动忽略）。
6. 若合并已通过补卡后，同一班次内有效时间点少于 2 个（即缺卡且无有效补卡，或 `t_in == t_out`），视为缺卡异常，该班次**不计入**加班时长。

## 四、加班时长核算与取整规则

1. **通用取整与起算门槛（全部班次与日类型均适用）**：
   - 先精确计算单次班次的原始有效加班时长（精确到秒）。
   - **单次有效加班时长不足 1.0 小时（3600 秒）的，该次加班不计入（记为 `0` 小时）**。
   - 达到 1.0 小时及以上的，按 **0.5 小时（1800 秒）向下取整**（例如 1 小时 25 分计为 `1.0` 小时，1 小时 45 分计为 `1.5` 小时）。

2. **普通工作日（含调休上班日）—— 延时加班（1.5 倍）**：
   - **白班**：`18:00–18:30` 为晚餐缓冲时段不计加班；**自当日 `18:30:00` 起算**延时加班。提前到岗（早于 `09:00`）不计加班。
     - 原始有效加班时长 = `max(0, t_out - max(t_in, 当日 18:30:00))`。
     - 示例：工作日 `08:50` 上班、`19:45` 下班，延时 `1小时15分`，按 0.5h 向下取整为 `1.0` 小时；若 `19:20` 下班，延时 `50分钟 < 1.0小时`，记为 `0` 小时。
   - **夜班**：次日 `06:00–06:30` 为交接班缓冲时段不计加班；**自次日 `06:30:00` 起算**延时加班。提前到岗（早于 `22:00`）不计加班。
     - 原始有效加班时长 = `max(0, t_out - max(t_in, 次日 06:30:00))`。
     - 示例：工作日夜班 `21:50` 上班、次日 `08:15` 下班，延时 `1小时45分`，向下取整为 `1.5` 小时。

3. **休息日（2.0 倍）与法定节假日（3.0 倍）—— 全程出勤加班**：
   - 休息日和法定节假日无标准出勤工时，白班与夜班均按实际出勤时段 `[t_in, t_out]` 全额计算（不再按 18:30 / 06:30 起算），但须扣除与规定餐休时段的**实际重叠时长**：
     - **白班**：扣除与 `[当日 12:00:00, 当日 13:00:00]`（午休）的重叠时长。
     - **夜班**：扣除与 `[次日 02:00:00, 次日 03:00:00]`（夜餐休）的重叠时长。
   - 原始有效加班时长 = `(t_out - t_in) - 餐休重叠时长`，再按通用规则向下取整（不足 1.0 小时记 0）。
   - **示例**：
     - 白班休息日 `09:05–17:45`：总长 8 小时 40 分，与 `12:00–13:00` 重叠 60 分，净 7 小时 40 分 → 计 `7.5` 小时。
     - 白班休息日 `12:20–16:10`：总长 3 小时 50 分，与 `12:00–13:00` 仅重叠 **40 分钟**，净 3 小时 10 分 → 计 `3.0` 小时。
     - 白班休息日 `09:05–11:45`：与 `12:00–13:00` 无重叠，净 2 小时 40 分 → 计 `2.5` 小时。
     - 夜班法定节假日 `10-03 21:50` 至 `10-04 06:45`：总长 8 小时 55 分，与 `10-04 02:00–03:00` 重叠 60 分，净 7 小时 55 分 → 计 `7.5` 小时（3.0 倍）。

## 五、加班费汇总与输出要求

1. 按员工分别累计 10 月全部有效班次的 `工作日加班小时`、`休息日加班小时`、`节假日加班小时`。
2. 加班费计算公式：
   `加班费 = 小时工资基数 × (工作日加班小时 × 1.5 + 休息日加班小时 × 2.0 + 节假日加班小时 × 3.0)`
   全程使用高精度十进制运算（如 `Decimal`），**合并计算总金额后，统一按四舍五入（逢五进一，`ROUND_HALF_UP`）保留两位小数**（不要先对三项分别舍入再相加）。
3. 结果输出至 `加班统计.xlsx`，包含 `排班表.csv` 中的全部员工（无加班者三项小时填 `0`，加班费填 `0.00`），按 `工号` 升序排列，`工号` 保留前导零文本格式。
"""
