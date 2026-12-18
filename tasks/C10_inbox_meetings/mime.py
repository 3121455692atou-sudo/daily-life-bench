"""Tiny deterministic MIME / iCalendar writer for C10 (standard library only).

Everything here is about *writing* files. Boundaries, Message-IDs and dates are
passed in by the caller, so the same seed always gives byte-identical .eml files.
"""
from __future__ import annotations

import base64
import email.utils
import quopri
from dataclasses import dataclass, field


# ------------------------------------------------------------------ headers

def _ew_one(s: str, cs: str, mode: str) -> str:
    b = s.encode(cs)
    if mode == "B":
        return f"=?{cs}?B?{base64.b64encode(b).decode()}?="
    q = "".join(chr(c) if (48 <= c <= 57 or 65 <= c <= 90 or 97 <= c <= 122) else
                ("_" if c == 32 else f"={c:02X}") for c in b)
    return f"=?{cs}?Q?{q}?="


def ew(text: str, cs: str = "utf-8", mode: str = "B") -> str:
    """RFC 2047 encoded words (folded), or the text itself when it is plain ASCII."""
    if text.isascii():
        return text
    words, cur = [], ""
    for ch in text:
        if cur and len(_ew_one(cur + ch, cs, mode)) > 72:
            words.append(_ew_one(cur, cs, mode))
            cur = ch
        else:
            cur += ch
    if cur:
        words.append(_ew_one(cur, cs, mode))
    return "\r\n ".join(words)


def addr(name: str, mail: str, cs: str = "utf-8") -> str:
    if not name:
        return f"<{mail}>"
    if name.isascii():
        return f'"{name}" <{mail}>' if " " in name or "," in name else f"{name} <{mail}>"
    return f"{ew(name, cs)} <{mail}>"


def addr_list(items, cs: str = "utf-8") -> str:
    return ",\r\n ".join(addr(n, m, cs) for n, m in items)


def rfc2231(name: str, value: str, cs: str = "utf-8") -> str:
    if value.isascii():
        return f'{name}="{value}"'
    pct = "".join(chr(b) if (chr(b).isalnum() and b < 128) or chr(b) in "._-" else f"%{b:02X}"
                  for b in value.encode(cs))
    return f"{name}*={cs}''{pct}"


# ------------------------------------------------------------------ MIME parts

@dataclass
class Part:
    ctype: str
    params: list = field(default_factory=list)        # already formatted "k=v" strings
    data: bytes = b""
    cte: str | None = None
    children: list | None = None
    boundary: str | None = None
    headers: list = field(default_factory=list)       # extra (name, value)


def _body(data: bytes, cte: str | None) -> bytes:
    if cte == "base64":
        return base64.encodebytes(data).replace(b"\n", b"\r\n")
    if cte == "quoted-printable":
        q = quopri.encodestring(data.replace(b"\r\n", b"\n"))
        if not q.endswith(b"\n"):
            q += b"\n"
        return q.replace(b"\n", b"\r\n")
    d = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return d if d.endswith(b"\r\n") else d + b"\r\n"


def render(p: Part, top: list | tuple = ()) -> bytes:
    hdrs = list(top)
    params = list(p.params)
    if p.children is not None:
        params.append(f'boundary="{p.boundary}"')
    ct = p.ctype
    if params:
        one = ct + "; " + "; ".join(params)
        ct = one if len(one) < 66 else ct + ";" + ";".join("\r\n\t" + x for x in params)
    hdrs.append(("Content-Type", ct))
    if p.children is None and p.cte:
        hdrs.append(("Content-Transfer-Encoding", p.cte))
    hdrs += p.headers
    head = "".join(f"{k}: {v}\r\n" for k, v in hdrs).encode("ascii")
    if p.children is None:
        return head + b"\r\n" + _body(p.data, p.cte)
    b = p.boundary.encode()
    out = head + b"\r\nThis is a multi-part message in MIME format.\r\n"
    for c in p.children:
        out += b"\r\n--" + b + b"\r\n" + render(c)
    out += b"\r\n--" + b + b"--\r\n"
    return out


def text_part(text: str, sub: str = "plain", cs: str = "utf-8", cte: str = "base64", extra=None) -> Part:
    return Part(f"text/{sub}", [f'charset="{cs}"'], text.replace("\n", "\r\n").encode(cs), cte,
                headers=list(extra or []))


def fmt_date(d) -> str:
    return email.utils.format_datetime(d)


# ------------------------------------------------------------------ iCalendar

def ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold_chars(line: str, enc: str) -> bytes:
    """RFC 5545 folding at 75 octets without splitting a character."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode(enc)
        if len(cur) + len(b) > 75:
            out.append(cur)
            cur = b" " + b
        else:
            cur += b
    out.append(cur)
    return b"\r\n".join(out)


def fold_octets(line: str, enc: str = "utf-8") -> bytes:
    """Naive folding every 75 octets -- may cut a UTF-8 sequence in half (seen in the wild)."""
    b = line.encode(enc)
    out = [b[:75]]
    b = b[75:]
    while b:
        out.append(b" " + b[:74])
        b = b[74:]
    return b"\r\n".join(out)


def splits_char(line: str, enc: str = "utf-8") -> bool:
    b = line.encode(enc)
    cuts = list(range(75, len(b), 74))
    for c in cuts:
        if 0x80 <= b[c] <= 0xBF:      # continuation byte right after the cut
            return True
    return False


def ics_bytes(lines: list[str], enc: str = "utf-8", naive_fold: bool = False) -> bytes:
    fold = (lambda s: fold_octets(s, enc)) if naive_fold else (lambda s: fold_chars(s, enc))
    return b"\r\n".join(fold(x) for x in lines) + b"\r\n"


VTZ = {
    "China Standard Time": [
        "BEGIN:VTIMEZONE", "TZID:China Standard Time",
        "BEGIN:STANDARD", "DTSTART:16010101T000000", "TZOFFSETFROM:+0800", "TZOFFSETTO:+0800", "END:STANDARD",
        "BEGIN:DAYLIGHT", "DTSTART:16010101T000000", "TZOFFSETFROM:+0800", "TZOFFSETTO:+0800", "END:DAYLIGHT",
        "END:VTIMEZONE"],
    "Pacific Standard Time": [
        "BEGIN:VTIMEZONE", "TZID:Pacific Standard Time",
        "BEGIN:STANDARD", "DTSTART:16011104T020000", "RRULE:FREQ=YEARLY;BYDAY=1SU;BYMONTH=11",
        "TZOFFSETFROM:-0700", "TZOFFSETTO:-0800", "END:STANDARD",
        "BEGIN:DAYLIGHT", "DTSTART:16010311T020000", "RRULE:FREQ=YEARLY;BYDAY=2SU;BYMONTH=3",
        "TZOFFSETFROM:-0800", "TZOFFSETTO:-0700", "END:DAYLIGHT",
        "END:VTIMEZONE"],
    "Customized Time Zone": [
        "BEGIN:VTIMEZONE", "TZID:Customized Time Zone",
        "BEGIN:STANDARD", "DTSTART:16010101T000000", "TZOFFSETFROM:+0900", "TZOFFSETTO:+0900", "END:STANDARD",
        "END:VTIMEZONE"],
    "America/Los_Angeles": [
        "BEGIN:VTIMEZONE", "TZID:America/Los_Angeles", "X-LIC-LOCATION:America/Los_Angeles",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0800", "TZOFFSETTO:-0700", "TZNAME:PDT",
        "DTSTART:19700308T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:-0700", "TZOFFSETTO:-0800", "TZNAME:PST",
        "DTSTART:19701101T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
        "END:VTIMEZONE"],
    "Europe/Berlin": [
        "BEGIN:VTIMEZONE", "TZID:Europe/Berlin", "X-LIC-LOCATION:Europe/Berlin",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "TZNAME:CEST",
        "DTSTART:19700329T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "TZNAME:CET",
        "DTSTART:19701025T030000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
        "END:VTIMEZONE"],
    "Asia/Shanghai": [
        "BEGIN:VTIMEZONE", "TZID:Asia/Shanghai", "X-LIC-LOCATION:Asia/Shanghai",
        "BEGIN:STANDARD", "TZOFFSETFROM:+0800", "TZOFFSETTO:+0800", "TZNAME:CST",
        "DTSTART:19700101T000000", "END:STANDARD",
        "END:VTIMEZONE"],
    "America/New_York": [
        "BEGIN:VTIMEZONE", "TZID:America/New_York", "X-LIC-LOCATION:America/New_York",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "TZNAME:EDT",
        "DTSTART:19700308T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "TZNAME:EST",
        "DTSTART:19701101T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
        "END:VTIMEZONE"],
    "Europe/London": [
        "BEGIN:VTIMEZONE", "TZID:Europe/London", "X-LIC-LOCATION:Europe/London",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0000", "TZOFFSETTO:+0100", "TZNAME:BST",
        "DTSTART:19700329T010000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0000", "TZNAME:GMT",
        "DTSTART:19701025T020000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
        "END:VTIMEZONE"],
}
