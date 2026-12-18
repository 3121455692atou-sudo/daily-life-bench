"""Reference solution: parses the .ics files and 说明.txt in the workdir (no generator internals).

Flags reproduce common mistakes (used by wrong/*.py).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
WEEK = [dt.date(2026, 10, 26) + dt.timedelta(days=i) for i in range(5)]
BYDAY = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
CN = "一二三四五六日"
MEET = dt.timedelta(minutes=45)

PEOPLE = {   # file, home zone, working windows (local minutes)
    "bj": ("日历/周晴_outlook.ics", "Asia/Shanghai", [(9 * 60, 18 * 60), (20 * 60, 23 * 60 + 30)]),
    "tom": ("日历/tom_ashby.ics", "Europe/London", [(9 * 60, 17 * 60 + 30)]),
    "dana": ("日历/dana_whitaker.ics", "America/New_York", [(8 * 60, 17 * 60)]),
}


class Flags(dict):
    def __getattr__(self, k):
        return self.get(k, False)


# ---------------------------------------------------------------- ics parsing

def unfold(text: str) -> list[str]:
    out: list[str] = []
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if ln[:1] in (" ", "\t") and out:
            out[-1] += ln[1:]
        elif ln:
            out.append(ln)
    return out


def split_outside_quotes(s: str, sep: str) -> list[str]:
    parts, cur, q = [], "", False
    for ch in s:
        if ch == '"':
            q = not q
        if ch == sep and not q:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def parse_prop(ln: str):
    q = False
    for i, ch in enumerate(ln):
        if ch == '"':
            q = not q
        elif ch == ":" and not q:
            head, value = ln[:i], ln[i + 1:]
            break
    else:
        return None
    parts = split_outside_quotes(head, ";")
    params = {}
    for x in parts[1:]:
        if "=" in x:
            k, v = x.split("=", 1)
            params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, value


def parse_calendar(text: str) -> dict:
    cal = {"props": {}, "events": [], "vtz": {}}
    stack: list[tuple[str, dict]] = []
    for ln in unfold(text):
        pr = parse_prop(ln)
        if pr is None:
            continue
        name, params, value = pr
        if name == "BEGIN":
            stack.append((value.upper(), {"props": [], "subs": []}))
            continue
        if name == "END":
            kind, comp = stack.pop()
            if kind == "VEVENT":
                cal["events"].append(comp["props"])
            elif kind == "VTIMEZONE":
                tzid = next(v for n, _, v in comp["props"] if n == "TZID")
                cal["vtz"][tzid] = comp["subs"]
            elif kind in ("STANDARD", "DAYLIGHT") and stack:
                stack[-1][1]["subs"].append((kind, comp["props"]))
            elif kind == "VCALENDAR":
                for n, _, v in comp["props"]:
                    cal["props"][n] = v
            continue
        if stack:
            stack[-1][1]["props"].append((name, params, value))
        else:
            cal["props"][name] = value
    return cal


def fixed(minutes: int) -> dt.tzinfo:
    return dt.timezone(dt.timedelta(minutes=minutes))


def zone(name: str, f: Flags) -> dt.tzinfo:
    if name == "Europe/London" and f.london_bst:
        return fixed(60)
    if name == "America/New_York" and f.ny_est:
        return fixed(-300)
    return ZoneInfo(name)


def resolve_tzid(tzid: str, cal: dict, f: Flags) -> dt.tzinfo:
    try:
        return zone(tzid, f)
    except Exception:
        pass
    if f.cst_as_utc:
        return UTC
    subs = cal["vtz"].get(tzid, [])
    offs = {v for kind, props in subs for n, _, v in props if n == "TZOFFSETTO"}
    if len(offs) == 1:
        o = offs.pop()
        sign = -1 if o.startswith("-") else 1
        return fixed(sign * (int(o[1:3]) * 60 + int(o[3:5])))
    raise ValueError(f"cannot resolve TZID {tzid}")


def parse_dt(value: str, params: dict, cal: dict, home: dt.tzinfo, f: Flags):
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value, "%Y%m%d").date()
    naive = dt.datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        if f.utc_as_local and "X-WR-TIMEZONE" in cal["props"]:
            return naive.replace(tzinfo=zone(cal["props"]["X-WR-TIMEZONE"], f))
        return naive.replace(tzinfo=UTC)
    if "TZID" in params:
        return naive.replace(tzinfo=resolve_tzid(params["TZID"], cal, f))
    return naive.replace(tzinfo=home)


def expand(start: dt.datetime, rule: dict, f: Flags, until_hint: dt.datetime):
    """Weekly/daily expansion. Correct way: step in the event's own wall-clock time."""
    base = start.astimezone(UTC) if f.rrule_utc else start
    freq = rule.get("FREQ")
    interval = int(rule.get("INTERVAL", "1"))
    count = None if f.ignore_count else (int(rule["COUNT"]) if "COUNT" in rule else None)
    until = None
    if "UNTIL" in rule and not f.ignore_count:
        u = rule["UNTIL"]
        until = (dt.datetime.strptime(u.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=UTC) if "T" in u
                 else dt.datetime.strptime(u, "%Y%m%d").replace(tzinfo=base.tzinfo) + dt.timedelta(days=1))
    days = sorted(BYDAY[x[-2:]] for x in rule["BYDAY"].split(",")) if "BYDAY" in rule else [base.weekday()]
    n = 0
    if freq == "WEEKLY":
        week0 = base.date() - dt.timedelta(days=base.weekday())
        w = 0
        while True:
            for wd in days:
                d = week0 + dt.timedelta(weeks=w, days=wd)
                cand = dt.datetime.combine(d, base.time(), tzinfo=base.tzinfo)
                if cand < base:
                    continue
                if cand > until_hint:
                    return
                if until is not None and cand > until:
                    return
                n += 1
                if count is not None and n > count:
                    return
                yield cand
            w += interval
    elif freq == "DAILY":
        cand = base
        while cand <= until_hint:
            if until is not None and cand > until:
                return
            n += 1
            if count is not None and n > count:
                return
            if cand.weekday() in days or "BYDAY" not in rule:
                yield cand
            cand = dt.datetime.combine(cand.date() + dt.timedelta(days=interval), base.time(), tzinfo=base.tzinfo)
    else:
        raise ValueError(f"unsupported FREQ {freq}")


def busy_of(cal: dict, home: dt.tzinfo, f: Flags):
    """Return (busy intervals [aware], blocked local dates)."""
    horizon = dt.datetime(2026, 11, 8, tzinfo=UTC)
    busy: list[tuple[dt.datetime, dt.datetime]] = []
    off: set[dt.date] = set()
    masters, overrides = {}, []
    for props in cal["events"]:
        d = {}
        for n, pa, v in props:
            d.setdefault(n, []).append((pa, v))
        if d.get("STATUS", [({}, "")])[0][1].upper() == "CANCELLED":
            continue
        transparent = d.get("TRANSP", [({}, "OPAQUE")])[0][1].upper() == "TRANSPARENT"
        if transparent and not f.transparent_busy:
            continue
        pa, v = d["DTSTART"][0]
        start = parse_dt(v, pa, cal, home, f)
        if "DTEND" in d:
            end = parse_dt(d["DTEND"][0][1], d["DTEND"][0][0], cal, home, f)
        else:
            end = start + dt.timedelta(days=1) if isinstance(start, dt.date) and not isinstance(start, dt.datetime) else start
        if not isinstance(start, dt.datetime):          # all-day
            if f.ignore_allday:
                continue
            last = end if f.allday_inclusive else end - dt.timedelta(days=1)
            x = start
            while x <= last:
                off.add(x)
                x += dt.timedelta(days=1)
            continue
        dur = end - start
        uid = d.get("UID", [({}, "")])[0][1]
        if "RECURRENCE-ID" in d:
            pa, v = d["RECURRENCE-ID"][0]
            overrides.append((uid, parse_dt(v, pa, cal, home, f), start, end))
            continue
        if "RRULE" in d:
            rule = dict(x.split("=", 1) for x in d["RRULE"][0][1].split(";") if "=" in x)
            ex = set()
            if not f.ignore_exdate:
                for pa, v in d.get("EXDATE", []):
                    for one in v.split(","):
                        ex.add(parse_dt(one, pa, cal, home, f).astimezone(UTC))
            occ = [o for o in expand(start, rule, f, horizon) if o.astimezone(UTC) not in ex]
            masters[uid] = [[o, o + dur] for o in occ]
        else:
            busy.append((start, end))
    for uid, rid, s, e in overrides:
        if not f.ignore_rid and uid in masters:
            masters[uid] = [x for x in masters[uid] if x[0].astimezone(UTC) != rid.astimezone(UTC)]
        busy.append((s, e))
    for lst in masters.values():
        busy.extend((a, b) for a, b in lst)
    return busy, off


# ---------------------------------------------------------------- rules from 说明.txt

def read_rules(workdir: Path) -> dict:
    t = (workdir / "说明.txt").read_text(encoding="utf-8")
    m = re.search(r"Dana\s*周([一二三四五])早上.*?纽约时间\s*(\d{1,2})(?:[:：](\d{2}))?", t)
    return {"dana_day": CN.index(m.group(1)), "dana_from": int(m.group(2)) * 60 + int(m.group(3) or 0)}


def solve_impl(workdir: Path, seed: int, **flags) -> list[str]:
    f = Flags(flags)
    workdir = Path(workdir)
    rules = read_rules(workdir)
    info = {}
    for who, (rel, zname, hours) in PEOPLE.items():
        home = zone(zname, f)
        cal = parse_calendar((workdir / rel).read_text(encoding="utf-8"))
        busy, off = busy_of(cal, home, f)
        info[who] = (home, hours, busy, off)

    def ok(who, s, e):
        home, hours, busy, off = info[who]
        ls, le = s.astimezone(home), e.astimezone(home)
        if ls.weekday() >= 5 or ls.date() in off or le.date() in off:
            return False
        m0 = ls.hour * 60 + ls.minute
        m1 = m0 + int((e - s).total_seconds() // 60)
        if not any(a <= m0 and m1 <= b for a, b in hours):
            return False
        if any(s < be and bs < e for bs, be in busy):
            return False
        if who == "tom" and ls.weekday() == 4 and m1 > 12 * 60:
            return False
        if who == "dana" and not f.ignore_rule and ls.weekday() == rules["dana_day"] and m0 < rules["dana_from"]:
            return False
        return True

    bj = info["bj"][0]
    out = []
    for d in WEEK:
        for k in range(48):
            s = dt.datetime(d.year, d.month, d.day, k // 2, 30 * (k % 2), tzinfo=bj)
            if all(ok(w, s, s + MEET) for w in PEOPLE):
                out.append(f"{s:%Y-%m-%d %H:%M}")
                break
        if len(out) == 3:
            break
    (workdir / "会议时间.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    return out


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
