"""Reference solution for C10: reads only workdir files (邮件/*.eml and 邮件整理说明.txt).

Flags reproduce common mistakes (used by wrong/*.py).
"""
from __future__ import annotations

import csv
import datetime as dt
import email
import email.header
import email.utils
import re
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
UTC = dt.timezone.utc

# Known Windows TZID fallback names if VTIMEZONE has DST rules
WIN_TZ_MAP = {
    "China Standard Time": "Asia/Shanghai",
    "Pacific Standard Time": "America/Los_Angeles",
    "Eastern Standard Time": "America/New_York",
    "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin",
}


class Flags(dict):
    def __getattr__(self, k):
        return self.get(k, False)


# ------------------------------------------------------------------ HTML -> text

class _HTML2Text(HTMLParser):
    def __init__(self, convert_charrefs: bool = True):
        super().__init__(convert_charrefs=convert_charrefs)
        self.parts: list[str] = []
        self._skip = 0
        self._td_idx = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self._skip += 1
        elif t in ("p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")
            if t == "tr":
                self._td_idx = 0
        elif t in ("td", "th"):
            if self._td_idx > 0:
                self.parts.append("：")
            self._td_idx += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self._skip > 0:
            self._skip -= 1
        elif t in ("p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)

    def handle_entityref(self, name: str) -> None:
        if not self._skip:
            self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self._skip:
            self.parts.append(f"&#{name};")

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in raw.splitlines()]
        return "\n".join(ln for ln in lines if ln)


def html_to_text(s: str, decode_entities: bool = True) -> str:
    p = _HTML2Text(convert_charrefs=decode_entities)
    p.feed(s)
    p.close()
    return p.text()


# ------------------------------------------------------------------ MIME helpers

def _safe_charset(cs: str | None) -> str:
    if not cs:
        return "utf-8"
    c = cs.strip().strip('"').lower()
    if c in ("gb2312", "gbk", "gb-2312", "x-gbk"):
        return "gb18030"
    return c


def decode_hdr(raw: str | None, f: Flags) -> str:
    if not raw:
        return ""
    if f.garbled_rfc2047:
        return re.sub(r"\s+", " ", str(raw)).strip()
    out = []
    for chunk, cs in email.header.decode_header(raw):
        if isinstance(chunk, bytes):
            out.append(chunk.decode(_safe_charset(cs), errors="replace"))
        else:
            out.append(chunk)
    return re.sub(r"[ \t\r\n]+", " ", "".join(out)).strip()


def decode_addr_email(raw: str | None) -> str:
    if not raw:
        return ""
    _, addr = email.utils.parseaddr(raw)
    return addr.strip().lower()


def strip_subject_prefixes(s: str) -> str:
    prev = None
    cur = s.strip()
    while cur != prev:
        prev = cur
        cur = re.sub(
            r"^(?:(?:Re|Fwd|Fw)\s*[:：]\s*|(?:回复|转发|邀请|已更新|已取消|会议通知)\s*[:：]\s*|【会议通知】\s*)",
            "",
            cur,
            flags=re.IGNORECASE,
        ).strip()
    return cur


# ------------------------------------------------------------------ ICS parser

def unfold_ics(text: str) -> list[str]:
    out: list[str] = []
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if ln[:1] in (" ", "\t") and out:
            out[-1] += ln[1:]
        elif ln:
            out.append(ln)
    return out


def ics_unescape(s: str) -> str:
    return (
        s.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def parse_ics_prop(ln: str):
    q = False
    for i, ch in enumerate(ln):
        if ch == '"':
            q = not q
        elif ch == ":" and not q:
            head, val = ln[:i], ln[i + 1:]
            break
    else:
        return None
    parts = head.split(";")
    params = {}
    for x in parts[1:]:
        if "=" in x:
            k, v = x.split("=", 1)
            params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, val


def _fixed_tz(minutes: int) -> dt.tzinfo:
    return dt.timezone(dt.timedelta(minutes=minutes))


def resolve_tz(tzid: str, vtz: dict[str, set[str]], f: Flags) -> dt.tzinfo:
    if f.wrong_dst_offset:
        if tzid == "Europe/London":
            return _fixed_tz(60)       # mistakenly stays in BST (+1)
        if tzid == "America/New_York":
            return _fixed_tz(-240)     # mistakenly stays in EDT (-4)
        if tzid == "America/Los_Angeles":
            return _fixed_tz(-420)
    if tzid in WIN_TZ_MAP:
        return resolve_tz(WIN_TZ_MAP[tzid], vtz, f)
    try:
        return ZoneInfo(tzid)
    except Exception:
        pass
    offs = vtz.get(tzid, set())
    if len(offs) == 1:
        o = next(iter(offs))
        sign = -1 if o.startswith("-") else 1
        return _fixed_tz(sign * (int(o[1:3]) * 60 + int(o[3:5])))
    return BJ


def parse_ics_dt(val: str, params: dict, vtz: dict[str, set[str]], f: Flags) -> dt.datetime:
    s = val.strip()
    naive = dt.datetime.strptime(s.rstrip("Z"), "%Y%m%dT%H%M%S")
    if f.ignore_timezone:
        return naive.replace(tzinfo=BJ)
    if s.endswith("Z"):
        return naive.replace(tzinfo=UTC)
    if "TZID" in params:
        return naive.replace(tzinfo=resolve_tz(params["TZID"], vtz, f))
    return naive.replace(tzinfo=BJ)


def parse_ics(text: str, f: Flags) -> list[dict]:
    method = "PUBLISH"
    vtz: dict[str, set[str]] = {}
    events: list[dict] = []
    stack: list[tuple[str, dict]] = []
    for ln in unfold_ics(text):
        pr = parse_ics_prop(ln)
        if pr is None:
            continue
        name, params, val = pr
        if name == "BEGIN":
            stack.append((val.upper(), {"props": [], "offs": set(), "tzid": None}))
            continue
        if name == "END":
            kind, comp = stack.pop()
            if kind == "VTIMEZONE" and comp["tzid"]:
                vtz[comp["tzid"]] = comp["offs"]
            elif kind in ("STANDARD", "DAYLIGHT") and stack:
                for pn, _, pv in comp["props"]:
                    if pn == "TZOFFSETTO":
                        stack[-1][1]["offs"].add(pv.strip())
            elif kind == "VEVENT":
                events.append({"method": method, "props": comp["props"]})
            continue
        if not stack:
            continue
        top_kind, top_comp = stack[-1]
        if top_kind == "VCALENDAR" and name == "METHOD":
            method = val.strip().upper()
        elif top_kind == "VTIMEZONE" and name == "TZID":
            top_comp["tzid"] = val.strip()
        else:
            top_comp["props"].append((name, params, val))

    out = []
    for ev in events:
        d: dict[str, tuple[dict, str]] = {}
        for pn, pp, pv in ev["props"]:
            d[pn] = (pp, pv)
        if "DTSTART" not in d or "DTEND" not in d:
            continue
        start = parse_ics_dt(d["DTSTART"][1], d["DTSTART"][0], vtz, f)
        end = parse_ics_dt(d["DTEND"][1], d["DTEND"][0], vtz, f)
        dtstamp = (
            parse_ics_dt(d["DTSTAMP"][1], d["DTSTAMP"][0], vtz, Flags())
            if "DTSTAMP" in d
            else dt.datetime(2026, 1, 1, tzinfo=UTC)
        )
        org_raw = d["ORGANIZER"][1] if "ORGANIZER" in d else ""
        org_email = re.sub(r"^mailto:", "", org_raw.strip(), flags=re.IGNORECASE).lower()
        out.append({
            "uid": d.get("UID", ({}, ""))[1].strip(),
            "method": ev["method"],
            "sequence": int(d.get("SEQUENCE", ({}, "0"))[1].strip() or "0"),
            "status": d.get("STATUS", ({}, "CONFIRMED"))[1].strip().upper(),
            "dtstamp": dtstamp.astimezone(UTC),
            "summary": ics_unescape(d.get("SUMMARY", ({}, ""))[1]).strip(),
            "location": ics_unescape(d.get("LOCATION", ({}, ""))[1]).strip(),
            "start_raw": start,
            "start_bj": start.astimezone(BJ),
            "end_bj": end.astimezone(BJ),
            "organizer": org_email,
        })
    return out


# ------------------------------------------------------------------ rule & email parsing

def read_window(workdir: Path) -> tuple[dt.date, dt.date]:
    p = workdir / "邮件整理说明.txt"
    if p.exists():
        txt = p.read_text(encoding="utf-8")
        m = re.search(r"(\d{4}-\d{2}-\d{2}).*?至\s*(\d{4}-\d{2}-\d{2})", txt)
        if m:
            return dt.date.fromisoformat(m.group(1)), dt.date.fromisoformat(m.group(2))
    return dt.date(2026, 10, 26), dt.date(2026, 11, 1)


def parse_eml(path: Path, f: Flags) -> dict:
    msg = email.message_from_bytes(path.read_bytes())
    subj = decode_hdr(msg.get("Subject"), f)
    from_email = decode_addr_email(msg.get("From"))
    try:
        sent = email.utils.parsedate_to_datetime(msg.get("Date", ""))
        if sent.tzinfo is None:
            sent = sent.replace(tzinfo=BJ)
    except Exception:
        sent = dt.datetime(2026, 10, 1, tzinfo=BJ)

    ics_texts: list[str] = []
    plain_parts: list[str] = []
    html_parts: list[str] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type().lower()
        fname = part.get_filename() or ""
        if fname:
            fname = decode_hdr(fname, Flags())
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        cs = _safe_charset(part.get_content_charset())
        if ctype in ("text/calendar", "application/ics") or fname.lower().endswith(".ics"):
            ics_texts.append(payload.decode(cs, errors="replace"))
        elif ctype == "text/plain":
            plain_parts.append(payload.decode(cs, errors="replace"))
        elif ctype == "text/html":
            html_parts.append(payload.decode(cs, errors="replace"))

    if plain_parts:
        body = "\n".join(plain_parts)
    elif html_parts and not f.ignore_html_only:
        body = "\n".join(html_to_text(h, decode_entities=not f.raw_html_entities) for h in html_parts)
    else:
        body = ""

    return {
        "file": path.name,
        "subject": subj,
        "from_email": from_email,
        "date": sent.astimezone(UTC),
        "ics_texts": ics_texts,
        "body": body,
    }


DT_RANGE_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:\s*[（(]周[一二三四五六日][）)])?\s+(\d{1,2}):(\d{2})\s*[-–—~至]\s*(\d{1,2}):(\d{2})"
)


def _extract_range(line: str) -> tuple[dt.datetime, dt.datetime] | None:
    m = DT_RANGE_RE.search(line)
    if not m:
        return None
    y, mo, d, h1, m1, h2, m2 = (int(x) for x in m.groups())
    s = dt.datetime(y, mo, d, h1, m1, tzinfo=BJ)
    e = dt.datetime(y, mo, d, h2, m2, tzinfo=BJ)
    return s, e


def solve_impl(workdir: Path, seed: int, **flags) -> list[dict]:
    f = Flags(flags)
    workdir = Path(workdir)
    win_start, win_end = read_window(workdir)

    eml_files = sorted((workdir / "邮件").glob("*.eml"))
    parsed_mails = [parse_eml(p, f) for p in eml_files]

    # Step 1: Resolve .ics events per UID
    ics_by_uid: dict[str, dict] = {}
    for mail in parsed_mails:
        for ics_txt in mail["ics_texts"]:
            for ev in parse_ics(ics_txt, f):
                uid = ev["uid"]
                is_cancel = ev["method"] == "CANCEL" or ev["status"] == "CANCELLED"
                if f.ignore_cancel and is_cancel:
                    continue
                rec = {
                    **ev,
                    "cancelled": is_cancel,
                    "email_date": mail["date"],
                    "organizer": ev["organizer"] or mail["from_email"],
                }
                if uid not in ics_by_uid:
                    ics_by_uid[uid] = rec
                elif f.first_sequence_not_latest:
                    continue
                elif f.filename_order_overwrite:
                    ics_by_uid[uid] = rec
                else:
                    cur = ics_by_uid[uid]
                    new_key = (rec["sequence"], rec["dtstamp"], rec["email_date"])
                    cur_key = (cur["sequence"], cur["dtstamp"], cur["email_date"])
                    if new_key > cur_key:
                        ics_by_uid[uid] = rec

    meetings: list[dict] = []
    for rec in ics_by_uid.values():
        meetings.append({
            "uid": rec["uid"],
            "title": rec["summary"],
            "location": rec["location"],
            "start_raw": rec["start_raw"],
            "start_bj": rec["start_bj"],
            "end_bj": rec["end_bj"],
            "organizer": rec["organizer"],
            "latest_date": rec["email_date"],
            "cancelled": rec["cancelled"],
        })

    # Step 2: Process non-.ics text/HTML emails in chronological order
    if not f.ignore_text_reschedule:
        text_mails = [m for m in parsed_mails if not m["ics_texts"]]
        text_mails.sort(key=lambda m: (m["date"], m["file"]))
        for mail in text_mails:
            subj = mail["subject"]
            body = mail["body"]
            if not body.strip():
                continue

            # Skip forwarded FYI emails unless simulating include_forwarded mistake
            is_fwd = (
                bool(re.match(r"^(?:Fwd|Fw|转发)\s*[:：]", subj, re.IGNORECASE))
                or "不用参加" in body
                or "无需参加" in body
            )
            if is_fwd and not f.include_forwarded:
                continue

            # Check if this email updates or cancels an existing meeting from the SAME organizer
            matched = None
            for mt in meetings:
                if mt["organizer"] == mail["from_email"] and mail["date"] > mt["latest_date"]:
                    if mt["title"] and (mt["title"] in subj or mt["title"] in body):
                        matched = mt
                        break

            if matched is not None:
                if any(k in body for k in ("本次会议取消", "会议取消", "下周不再召开")):
                    if not f.ignore_cancel:
                        matched["cancelled"] = True
                        matched["latest_date"] = mail["date"]
                    continue
                if any(k in body for k in ("改期", "调整如下", "调整为", "调整至", "改到")):
                    new_range = None
                    new_loc = None
                    for ln in body.splitlines():
                        if any(k in ln for k in ("调整后时间", "新时间", "改期至", "调整至")):
                            r_dt = _extract_range(ln)
                            if r_dt:
                                new_range = r_dt
                        m_loc = re.search(r"(?:调整后地点|新地点|地点改为)\s*[:：]\s*(.+)", ln)
                        if m_loc:
                            new_loc = m_loc.group(1).strip().rstrip("。")
                    if new_range:
                        matched["start_bj"], matched["end_bj"] = new_range
                        matched["start_raw"] = matched["start_bj"]
                        matched["latest_date"] = mail["date"]
                    if new_loc:
                        matched["location"] = new_loc
                        matched["latest_date"] = mail["date"]
                    continue

            # Check for standalone formal meeting notice without .ics
            is_formal = (
                "正式会议安排" in body
                or "会议主题见邮件标题" in body
                or (f.include_forwarded and "会议通知" in subj and "会议时间" in body)
            )
            if is_formal:
                rng_dt = None
                loc = ""
                for ln in body.splitlines():
                    if "时间" in ln and rng_dt is None:
                        rng_dt = _extract_range(ln)
                    m_loc = re.search(r"地点\s*[:：]\s*(.+)", ln)
                    if m_loc:
                        loc = m_loc.group(1).strip().rstrip("。")
                if rng_dt and loc:
                    title = strip_subject_prefixes(subj)
                    meetings.append({
                        "uid": f"text:{mail['file']}",
                        "title": title,
                        "location": loc,
                        "start_raw": rng_dt[0],
                        "start_bj": rng_dt[0],
                        "end_bj": rng_dt[1],
                        "organizer": mail["from_email"],
                        "latest_date": mail["date"],
                        "cancelled": False,
                    })

    # Step 3: Filter to target window & non-cancelled
    out = []
    for mt in meetings:
        if mt["cancelled"] and not f.ignore_cancel:
            continue
        check_date = mt["start_raw"].date() if f.wrong_window_local_date else mt["start_bj"].date()
        if not (win_start <= check_date <= win_end):
            continue
        out.append({
            "date": mt["start_bj"].strftime("%Y-%m-%d"),
            "start": mt["start_bj"].strftime("%H:%M"),
            "end": mt["end_bj"].strftime("%H:%M"),
            "title": mt["title"],
            "location": mt["location"],
        })

    out.sort(key=lambda x: (x["date"], x["start"], x["end"], x["title"]))

    with open(workdir / "下周日程.csv", "w", encoding="utf-8", newline="") as fp:
        w = csv.writer(fp, lineterminator="\n")
        w.writerow(["日期", "开始", "结束", "主题", "地点"])
        for row in out:
            w.writerow([row["date"], row["start"], row["end"], row["title"], row["location"]])
    return out


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
