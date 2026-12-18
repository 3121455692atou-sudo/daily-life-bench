"""Generator for C08: three calendars (Beijing / London / New York) in the week Europe left DST but the US did not.

Each event is written to .ics AND its true occurrences in the target week are recorded directly
(constructive truth). `truth()` never parses the .ics files.

Day roles (Mon..Thu, seeded): one day is the Beijing user's all-day leave; the other three are
answer days, each pinned by a different trap:
  L  : London weekly 12:00-13:00 (DTSTART in BST) blocks BJ 20:00-21:00; NY standup blocks ~21:00 -> 21:30
  ER : London weekly instance EXDATE'd, NY weekly 08:00 EDT instance moved by RECURRENCE-ID,
       a Beijing weekly evening class that ended (COUNT), a Beijing lunch (12:00 CST) -> 20:00
  P  : Dana's personal rule "not before 09:30/10:00 New York time" -> 21:30 / 22:00
Friday is out (Tom: no meetings Friday afternoon London time).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

from lib.common import rng, write

BJ = ZoneInfo("Asia/Shanghai")
LON = ZoneInfo("Europe/London")
NYC = ZoneInfo("America/New_York")
UTC = dt.timezone.utc

WEEK = [dt.date(2026, 10, 26) + dt.timedelta(days=i) for i in range(5)]   # Mon..Fri
SEP_MON = dt.date(2026, 9, 7)
BYDAY = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
CN = "一二三四五六日"
MEET = dt.timedelta(minutes=45)
STAMP = "20261023T013000Z"

FILES = {"bj": "日历/周晴_outlook.ics", "tom": "日历/tom_ashby.ics", "dana": "日历/dana_whitaker.ics"}
ZONE = {"bj": BJ, "tom": LON, "dana": NYC}
# working windows in local minutes, Mon-Fri
HOURS = {"bj": [(9 * 60, 18 * 60), (20 * 60, 23 * 60 + 30)], "tom": [(9 * 60, 17 * 60 + 30)], "dana": [(8 * 60, 17 * 60)]}


def params(seed: int) -> dict:
    r = rng(seed, "params")
    leave = r.choice([0, 1, 2])
    tdays = [d for d in range(4) if d != leave]
    roles = ["L", "ER", "P"]
    r.shuffle(roles)
    day = dict(zip(roles, tdays))
    others = [d for d in range(5) if d != day["ER"]]
    return {
        "leave": leave,
        "day": day,
        "transp_day": r.choice(tdays),
        "transp_owner": r.choice(["tom", "dana"]),
        "bj_reminder_day": r.choice([leave, 4]),
        "rule": r.choice([(9, 30), (10, 0)]),
        "standup_min": r.choice([0, 15]),
        "course_count": r.randint(5, 7),
        "family_day": r.choice([day["L"], day["ER"], 4]),
        "budget_day": r.randrange(5),
        "review_day": r.choice(others),
        "interview_day": r.choice(others),
        "dentist_day": r.randrange(5),
        "uid": r.getrandbits(40),
    }


# ---------------------------------------------------------------- ics helpers

def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line: str) -> str:
    """RFC 5545 folding at 75 octets without splitting UTF-8 characters."""
    out, cur, limit = [], "", 75
    for ch in line:
        if len((cur + ch).encode("utf-8")) > limit:
            out.append(cur)
            cur, limit = ch, 74
        else:
            cur += ch
    out.append(cur)
    return "\r\n ".join(out)


def fmt_local(d: dt.datetime) -> str:
    return d.strftime("%Y%m%dT%H%M%S")


def fmt_utc(d: dt.datetime) -> str:
    return d.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def at(day: dt.date, h: int, m: int, tz) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=tz)


def first_on_or_after(d: dt.date, wd: int) -> dt.date:
    return d + dt.timedelta(days=(wd - d.weekday()) % 7)


class Cal:
    def __init__(self, who: str):
        self.who = who
        self.events: list[list[str]] = []
        self.busy: list[tuple[dt.datetime, dt.datetime]] = []   # true busy in target week (aware)
        self.off: set[dt.date] = set()                          # local dates blocked all day

    def add(self, lines: list[str]) -> None:
        self.events.append(["BEGIN:VEVENT"] + lines + ["END:VEVENT"])


def _uid(p: dict, who: str, n: int) -> str:
    return f"{p['uid']:010x}{who}{n:03d}"


# ---------------------------------------------------------------- calendars

def build_bj(p: dict) -> Cal:
    """Outlook export, TZID 'China Standard Time' (Windows name) with its own VTIMEZONE."""
    c = Cal("bj")
    TZ = "China Standard Time"
    day = p["day"]
    n = [0]

    def ev(summary, start, end, extra=(), busy=True, rrule=None, loc=""):
        n[0] += 1
        uid = "040000008200E00074C5B7101A82E008000000000" + _uid(p, "bj", n[0]).upper()
        lines = ["CLASS:PUBLIC", "CREATED:20260901T020000Z", f"DTEND;TZID={TZ}:{fmt_local(end)}",
                 f"DTSTAMP:{STAMP}", f"DTSTART;TZID={TZ}:{fmt_local(start)}", "LAST-MODIFIED:20261020T091500Z"]
        if loc:
            lines.append(f"LOCATION:{esc(loc)}")
        lines += ["PRIORITY:5"]
        if rrule:
            lines.append(f"RRULE:{rrule}")
        lines += ["SEQUENCE:0", f"SUMMARY;LANGUAGE=zh-cn:{esc(summary)}", "TRANSP:OPAQUE", f"UID:{uid}",
                  "X-MICROSOFT-CDO-BUSYSTATUS:BUSY", "X-MICROSOFT-CDO-IMPORTANCE:1", *extra]
        c.add(lines)

    def allday(summary, d0, d1, status, transp):
        n[0] += 1
        uid = "040000008200E00074C5B7101A82E008000000000" + _uid(p, "bj", n[0]).upper()
        c.add(["CLASS:PUBLIC", "CREATED:20260901T020000Z", f"DTEND;VALUE=DATE:{d1:%Y%m%d}", f"DTSTAMP:{STAMP}",
               f"DTSTART;VALUE=DATE:{d0:%Y%m%d}", "LAST-MODIFIED:20261020T091500Z", "PRIORITY:5", "SEQUENCE:0",
               f"SUMMARY;LANGUAGE=zh-cn:{esc(summary)}", f"TRANSP:{transp}", f"UID:{uid}",
               f"X-MICROSOFT-CDO-BUSYSTATUS:{status}", "X-MICROSOFT-CDO-ALLDAYEVENT:TRUE"])

    # weekly department meeting, Monday morning (daytime)
    s = at(dt.date(2026, 3, 2), 10, 0, BJ)
    ev("部门周会", s, s + dt.timedelta(hours=1), rrule="FREQ=WEEKLY;BYDAY=MO;WKST=SU", loc="7楼大会议室")
    c.busy.append((at(WEEK[0], 10, 0, BJ), at(WEEK[0], 11, 0, BJ)))

    # ended evening class on the ER weekday (COUNT ran out before the target week)
    wd = day["ER"]
    s = at(first_on_or_after(SEP_MON, wd), 20, 0, BJ)
    ev("雅思口语课（线上）", s, s + dt.timedelta(hours=1),
       rrule=f"FREQ=WEEKLY;COUNT={p['course_count']};BYDAY={BYDAY[wd]};WKST=SU", loc="腾讯会议",
       extra=["DESCRIPTION:秋季班\\, 共" + str(p["course_count"]) + "节。老师说课件会发到邮箱\\, 课后作业周末前交。"])

    # last week's evening call (outside target week)
    s = at(dt.date(2026, 10, 21), 20, 30, BJ)
    ev("和伦敦办公室对一下Q4排期", s, s + dt.timedelta(hours=1), loc="Teams")

    # daytime one-offs in the target week
    s = at(WEEK[p["review_day"]], 14, 0, BJ)
    ev("季度预算评审", s, s + dt.timedelta(minutes=90), loc="5楼 501")
    c.busy.append((s, s + dt.timedelta(minutes=90)))
    s = at(WEEK[p["interview_day"]], 16, 0, BJ)
    ev("面试（产品经理岗，二面）", s, s + dt.timedelta(hours=1), loc="3楼 小会议室B")
    c.busy.append((s, s + dt.timedelta(hours=1)))
    # lunch on the ER day: 12:00 CST; misreading the Windows TZID as UTC puts it at BJ 20:00
    s = at(WEEK[day["ER"]], 12, 0, BJ)
    ev("和渠道部吃饭", s, s + dt.timedelta(hours=1), loc="楼下湘菜馆")
    c.busy.append((s, s + dt.timedelta(hours=1)))
    # family video call late evening (does not decide any earliest slot)
    s = at(WEEK[p["family_day"]], 22, 30, BJ)
    ev("跟爸妈视频", s, s + dt.timedelta(hours=1))
    c.busy.append((s, s + dt.timedelta(hours=1)))

    # all-day: leave (OOF, blocks the whole day) and a free reminder
    lv = WEEK[p["leave"]]
    allday("年假", lv, lv + dt.timedelta(days=1), "OOF", "OPAQUE")
    c.off.add(lv)
    rd = WEEK[p["bj_reminder_day"]]
    allday("提醒：交下季度差旅预算表", rd, rd + dt.timedelta(days=1), "FREE", "TRANSPARENT")
    return c


def build_tom(p: dict) -> Cal:
    """Google export, TZID=Europe/London with VTIMEZONE. Recurring events started in BST (September)."""
    c = Cal("tom")
    day = p["day"]
    n = [0]

    def ev(summary, start, end, rrule=None, exdates=(), loc="", desc="", transp="OPAQUE"):
        n[0] += 1
        lines = [f"DTSTART;TZID=Europe/London:{fmt_local(start)}", f"DTEND;TZID=Europe/London:{fmt_local(end)}"]
        if rrule:
            lines.append(f"RRULE:{rrule}")
        lines += list(exdates)
        lines += [f"DTSTAMP:{STAMP}", f"UID:{_uid(p, 'tom', n[0])}@google.com", "CREATED:20260820T101500Z",
                  f"DESCRIPTION:{esc(desc)}", "LAST-MODIFIED:20261021T083000Z", f"LOCATION:{esc(loc)}",
                  "SEQUENCE:0", "STATUS:CONFIRMED", f"SUMMARY:{esc(summary)}", f"TRANSP:{transp}"]
        c.add(lines)

    def allday(summary, d0, d1, transp, desc=""):
        n[0] += 1
        c.add([f"DTSTART;VALUE=DATE:{d0:%Y%m%d}", f"DTEND;VALUE=DATE:{d1:%Y%m%d}", f"DTSTAMP:{STAMP}",
               f"UID:{_uid(p, 'tom', n[0])}@google.com", "CREATED:20260901T090000Z", f"DESCRIPTION:{esc(desc)}",
               "LAST-MODIFIED:20261019T160000Z", "LOCATION:", "SEQUENCE:0", "STATUS:CONFIRMED",
               f"SUMMARY:{esc(summary)}", f"TRANSP:{transp}"])

    # Monday ops sync, London morning (BJ late afternoon) - daytime noise
    s = at(SEP_MON, 9, 30, LON)
    ev("Ops sync", s, s + dt.timedelta(minutes=30), rrule="FREQ=WEEKLY;WKST=MO;BYDAY=MO", loc="Zoom")
    c.busy.append((at(WEEK[0], 9, 30, LON), at(WEEK[0], 10, 0, LON)))

    # Lunch & Learn: weekly on the L and ER weekdays, 12:00-13:00 London local, DTSTART in BST
    wds = sorted([day["L"], day["ER"]])
    s = at(first_on_or_after(SEP_MON, wds[0]), 12, 0, LON)
    past = at(first_on_or_after(dt.date(2026, 10, 5), wds[1]), 12, 0, LON)          # skipped in BST
    this = at(WEEK[day["ER"]], 12, 0, LON)                                             # skipped this week
    exd = [f"EXDATE;TZID=Europe/London:{fmt_local(past)}", f"EXDATE;TZID=Europe/London:{fmt_local(this)}"]
    ev("Lunch & Learn", s, s + dt.timedelta(hours=1), rrule=f"FREQ=WEEKLY;WKST=MO;BYDAY={BYDAY[wds[0]]},{BYDAY[wds[1]]}",
       exdates=exd, loc="Kitchen / 3rd floor",
       desc="Bring your own lunch. Speaker rota is on the wiki.")
    c.busy.append((at(WEEK[day["L"]], 12, 0, LON), at(WEEK[day["L"]], 13, 0, LON)))

    # Thursday 1:1, London morning
    s = at(first_on_or_after(SEP_MON, 3), 10, 0, LON)
    ev("1:1 Priya / Tom", s, s + dt.timedelta(minutes=30), rrule="FREQ=WEEKLY;WKST=MO;BYDAY=TH", loc="Priya's desk")
    c.busy.append((at(WEEK[3], 10, 0, LON), at(WEEK[3], 10, 30, LON)))

    # budget review late afternoon London (BJ 23:00) - only bites the 22:30 slot
    s = at(WEEK[p["budget_day"]], 15, 0, LON)
    ev("Budget review w/ finance", s, s + dt.timedelta(hours=1), loc="Room 2.14")
    c.busy.append((s, s + dt.timedelta(hours=1)))

    # last week's meeting at a time that would matter if it were this week
    s = at(dt.date(2026, 10, 20), 13, 0, LON)
    ev("Vendor demo", s, s + dt.timedelta(hours=1), loc="Teams")

    # all-day: leave in the following week (outside target), a free reminder in the target week
    allday("Annual leave", dt.date(2026, 11, 2), dt.date(2026, 11, 5), "OPAQUE", "Back Thursday 5th")
    if p["transp_owner"] == "tom":
        td = WEEK[p["transp_day"]]
        allday("Car MOT due - book garage", td, td + dt.timedelta(days=1), "TRANSPARENT")
    return c


def build_dana(p: dict) -> Cal:
    """Export with every time in UTC (Z). X-WR-TIMEZONE says New York but the values are UTC."""
    c = Cal("dana")
    day = p["day"]
    n = [0]

    def ev(summary, start, end, rrule=None, exdates=(), extra=(), loc="", uid=None, transp="OPAQUE", seq=0):
        n[0] += 1
        lines = [f"DTSTART:{fmt_utc(start)}", f"DTEND:{fmt_utc(end)}"]
        if rrule:
            lines.append(f"RRULE:{rrule}")
        lines += list(exdates)
        lines += [f"DTSTAMP:{STAMP}", f"UID:{uid or _uid(p, 'dana', n[0]) + '@cal.example.net'}", *extra,
                  "CREATED:20260825T140000Z", "LAST-MODIFIED:20261022T190500Z", f"LOCATION:{esc(loc)}",
                  f"SEQUENCE:{seq}", "STATUS:CONFIRMED", f"SUMMARY:{esc(summary)}", f"TRANSP:{transp}"]
        c.add(lines)

    def allday(summary, d0, d1, transp):
        n[0] += 1
        c.add([f"DTSTART;VALUE=DATE:{d0:%Y%m%d}", f"DTEND;VALUE=DATE:{d1:%Y%m%d}", f"DTSTAMP:{STAMP}",
               f"UID:{_uid(p, 'dana', n[0])}@cal.example.net", "CREATED:20260901T150000Z",
               "LAST-MODIFIED:20261015T120000Z", "LOCATION:", "SEQUENCE:0", "STATUS:CONFIRMED",
               f"SUMMARY:{esc(summary)}", f"TRANSP:{transp}"])

    # team standup 09:00/09:15 EDT on every weekday except the school-run day
    sm = p["standup_min"]
    wds = [d for d in range(5) if d != day["P"]]
    s = at(first_on_or_after(SEP_MON, wds[0]), 13, sm, UTC)
    hol = at(first_on_or_after(dt.date(2026, 10, 12), wds[0]), 13, sm, UTC)
    ev("Team standup", s, s + dt.timedelta(minutes=15),
       rrule="FREQ=WEEKLY;WKST=MO;BYDAY=" + ",".join(BYDAY[d] for d in wds),
       exdates=[f"EXDATE:{fmt_utc(hol)}"], loc="https://meet.example.net/standup")
    for d in wds:
        b = at(WEEK[d], 13, sm, UTC)
        c.busy.append((b, b + dt.timedelta(minutes=15)))

    # vendor check-in, weekly on the ER weekday 12:00Z (08:00 EDT); this week's instance moved
    wd = day["ER"]
    s = at(first_on_or_after(SEP_MON, wd), 12, 0, UTC)
    vuid = _uid(p, "dana", 99) + "@cal.example.net"
    ev("Vendor check-in (Kestrel Logistics)", s, s + dt.timedelta(minutes=30), rrule=f"FREQ=WEEKLY;BYDAY={BYDAY[wd]}",
       loc="Zoom", uid=vuid)

    # weekly 1:1 with manager 14:00 EDT (18:00Z) on Wednesday
    s = at(first_on_or_after(SEP_MON, 2), 18, 0, UTC)
    ev("1:1 w/ Rachel", s, s + dt.timedelta(minutes=30), rrule="FREQ=WEEKLY;BYDAY=WE", loc="Rachel's office")
    c.busy.append((at(WEEK[2], 18, 0, UTC), at(WEEK[2], 18, 30, UTC)))

    # dentist late afternoon NY
    s = at(WEEK[p["dentist_day"]], 20, 0, UTC)
    ev("Dentist", s, s + dt.timedelta(hours=1), loc="")
    c.busy.append((s, s + dt.timedelta(hours=1)))

    # all-day: OOO last week, maybe a free reminder this week
    allday("OOO - school break", dt.date(2026, 10, 19), dt.date(2026, 10, 21), "OPAQUE")
    if p["transp_owner"] == "dana":
        td = WEEK[p["transp_day"]]
        allday("Payroll cutoff (reminder)", td, td + dt.timedelta(days=1), "TRANSPARENT")

    # overrides go at the end of the export, far from their masters
    old = at(dt.date(2026, 10, 12) + dt.timedelta(days=wd), 12, 0, UTC)
    new = at(dt.date(2026, 10, 12) + dt.timedelta(days=wd), 15, 0, UTC)
    ev("Vendor check-in (Kestrel Logistics)", new, new + dt.timedelta(minutes=30), loc="Zoom", uid=vuid,
       extra=[f"RECURRENCE-ID:{fmt_utc(old)}"], seq=1)
    old = at(WEEK[wd], 12, 0, UTC)
    new = at(WEEK[wd], 14, 30, UTC)
    ev("Vendor check-in (Kestrel Logistics)", new, new + dt.timedelta(minutes=30), loc="Zoom", uid=vuid,
       extra=[f"RECURRENCE-ID:{fmt_utc(old)}"], seq=2)
    c.busy.append((new, new + dt.timedelta(minutes=30)))
    return c


# ---------------------------------------------------------------- files

VTZ_CST = ["BEGIN:VTIMEZONE", "TZID:China Standard Time", "BEGIN:STANDARD", "DTSTART:16010101T000000",
           "TZOFFSETFROM:+0800", "TZOFFSETTO:+0800", "END:STANDARD", "END:VTIMEZONE"]
VTZ_LON = ["BEGIN:VTIMEZONE", "TZID:Europe/London", "X-LIC-LOCATION:Europe/London",
           "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0000", "TZOFFSETTO:+0100", "TZNAME:BST", "DTSTART:19700329T010000",
           "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
           "BEGIN:STANDARD", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0000", "TZNAME:GMT", "DTSTART:19701025T020000",
           "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD", "END:VTIMEZONE"]


def ics_text(cal: Cal) -> str:
    if cal.who == "bj":
        head = ["BEGIN:VCALENDAR", "PRODID:-//Microsoft Corporation//Outlook 16.0 MIMEDIR//EN", "VERSION:2.0",
                "METHOD:PUBLISH", "X-CALSTART:20260302T020000Z", "X-CALEND:20261231T000000Z",
                "X-WR-CALNAME:周晴的日历", *VTZ_CST]
    elif cal.who == "tom":
        head = ["BEGIN:VCALENDAR", "PRODID:-//Google Inc//Google Calendar 70.9054//EN", "VERSION:2.0",
                "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Tom Ashby", "X-WR-TIMEZONE:Europe/London",
                *VTZ_LON]
    else:
        head = ["BEGIN:VCALENDAR", "PRODID:-//Example Groupware//CalSync 4.2//EN", "VERSION:2.0",
                "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Dana Whitaker (work)",
                "X-WR-TIMEZONE:America/New_York"]
    lines = head + [ln for e in cal.events for ln in e] + ["END:VCALENDAR"]
    return "".join(fold(ln) + "\r\n" for ln in lines)


def notes_text(p: dict) -> str:
    wd = CN[p["day"]["P"]]
    if p["rule"] == (9, 30):
        rule = f"- Dana 周{wd}早上要送孩子上学，纽约时间 9:30 之前别给她排会。"
    else:
        rule = f"- Dana 周{wd}早上固定去做康复理疗，纽约时间 10:00 之前都不行。"
    return NOTES.format(rule=rule)


NOTES = """下周跨时区会议 —— 三个人的情况（我自己记的）

开会的人：
- 我（周晴），北京
- Tom Ashby，伦敦办公室
- Dana Whitaker，纽约办公室

日历都从各自的系统里导出来了，在 日历/ 文件夹：
- 周晴_outlook.ics     我的 Outlook 导出的
- tom_ashby.ics        Tom 从 Google 日历导的
- dana_whitaker.ics    Dana 公司系统导的，她说导出来的时间全是 UTC

工作时间（都是各自当地时间，周一到周五；会议得整个落在工作时间里）：
- 我：09:00–18:00。另外跟欧美开会一般在晚上，晚上 20:00–23:30 也算我的工作时间，只要 23:30 前能结束就行。
- Tom：09:00–17:30
- Dana：08:00–17:00

额外要求：
- Tom 周五下午不开会（伦敦时间中午 12 点以后都不行）。
{rule}
- 日历里请假、年假、外出这种全天的，那一整天都别排。全天的提醒（交材料、续费、生日之类，导出来显示是“空闲”的）不算占用。
- 会议和别的安排首尾挨着没关系，不用留空档。
"""


def scenario(seed: int) -> dict:
    p = params(seed)
    return {"p": p, "cals": {"bj": build_bj(p), "tom": build_tom(p), "dana": build_dana(p)}}


def files(seed: int) -> dict[str, bytes]:
    sc = scenario(seed)
    out = {FILES[k]: ics_text(c).encode("utf-8") for k, c in sc["cals"].items()}
    out["说明.txt"] = notes_text(sc["p"]).encode("utf-8")
    return out


def render(workdir: Path, seed: int) -> None:
    for rel, data in files(seed).items():
        write(Path(workdir) / rel, data)


# ---------------------------------------------------------------- truth

def _ok(person: str, s: dt.datetime, e: dt.datetime, cal: Cal, p: dict) -> bool:
    tz = ZONE[person]
    ls = s.astimezone(tz)
    le = e.astimezone(tz)
    if ls.weekday() >= 5 or ls.date() in cal.off or le.date() in cal.off:
        return False
    m0 = ls.hour * 60 + ls.minute
    m1 = m0 + int((e - s).total_seconds() // 60)
    if not any(a <= m0 and m1 <= b for a, b in HOURS[person]):
        return False
    if any(s < be and bs < e for bs, be in cal.busy):
        return False
    if person == "tom" and ls.weekday() == 4 and m1 > 12 * 60:
        return False
    if person == "dana" and ls.weekday() == p["day"]["P"] and m0 < p["rule"][0] * 60 + p["rule"][1]:
        return False
    return True


def truth(seed: int) -> list[str]:
    sc = scenario(seed)
    p = sc["p"]
    out = []
    for d in WEEK:
        for k in range(48):
            s = at(d, k // 2, 30 * (k % 2), BJ)
            if all(_ok(w, s, s + MEET, sc["cals"][w], p) for w in ("bj", "tom", "dana")):
                out.append(f"{s:%Y-%m-%d %H:%M}")
                break
        if len(out) == 3:
            break
    assert len(out) == 3, out
    return out
