"""Reference solution for B05 (cn_date_parser).

Reads ONLY from workdir (never imports gen.py).
Provides build_parser_code(...) so wrong/*.py can cleanly isolate individual bugs.
"""
from __future__ import annotations

from pathlib import Path

PARSER_TEMPLATE = r'''"""中文时间字符串解析模块（严格按 docs/格式说明.md 实现）."""
from __future__ import annotations

import datetime as dt
import re

TZ_CN = dt.timezone(dt.timedelta(hours=8))

_NO_TZ_CONVERT = __NO_TZ_CONVERT__
_WRONG_YEAR_INFER = __WRONG_YEAR_INFER__
_NOON_PLUS_12 = __NOON_PLUS_12__
_NO_FULLWIDTH_CN_NUM = __NO_FULLWIDTH_CN_NUM__
_REPLACE_DAY_BUG = __REPLACE_DAY_BUG__

_FW_TRANS = str.maketrans(
    "０１２３４５６７８９：／－．　\u00a0",
    "0123456789:/-.  ",
)

_PREFIX_RE = re.compile(
    r"^(?:最后编辑于|最后更新于|最后修改于|发表时间|发布时间|更新时间|发表于|发布于|编辑于|更新于|修改于|时间)\s*:?\s*"
)

_CN_DIGITS = {
    "零": 0, "〇": 0,
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

_NUM_PAT = r"[0-9]+" if _NO_FULLWIDTH_CN_NUM else r"[0-9零〇一二两三四五六七八九十]+"
_PERIODS = r"(?:凌晨|半夜|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|夜间)"


def _parse_int(token: str) -> int:
    if token.isdigit():
        return int(token)
    if _NO_FULLWIDTH_CN_NUM:
        raise ValueError(f"unsupported numeral: {token!r}")
    if "十" in token:
        left, right = token.split("十", 1)
        if left == "":
            tens = 1
        elif len(left) == 1 and left in _CN_DIGITS:
            tens = _CN_DIGITS[left]
        else:
            raise ValueError(f"invalid Chinese numeral: {token!r}")
        if right == "":
            ones = 0
        elif len(right) == 1 and right in _CN_DIGITS:
            ones = _CN_DIGITS[right]
        else:
            raise ValueError(f"invalid Chinese numeral: {token!r}")
        return tens * 10 + ones
    val = 0
    for ch in token:
        if ch not in _CN_DIGITS:
            raise ValueError(f"invalid Chinese numeral: {token!r}")
        val = val * 10 + _CN_DIGITS[ch]
    return val


def _normalize(text: str) -> str:
    s = text.strip()
    if not _NO_FULLWIDTH_CN_NUM:
        s = s.translate(_FW_TRANS).strip()
        while True:
            s2 = _PREFIX_RE.sub("", s, count=1).strip()
            if s2 == s:
                break
            s = s2
    return re.sub(r"\s+", " ", s).strip()


def _apply_period(period: str | None, hour: int) -> tuple[int, int]:
    """Return (hour_24, day_rollover)."""
    if period is None:
        if 0 <= hour <= 23:
            return hour, 0
        raise ValueError(f"hour out of range: {hour}")

    if _NOON_PLUS_12:
        if period in ("中午", "下午", "傍晚", "晚上", "晚间", "夜间"):
            return hour + 12, 0
        return hour, 0

    if period in ("凌晨", "半夜"):
        if hour == 12:
            return 0, 0
        if 0 <= hour <= 5:
            return hour, 0
        raise ValueError(f"invalid hour {hour} for {period}")

    if period in ("清晨", "早上", "早晨", "上午"):
        if 1 <= hour <= 12:
            return hour, 0
        raise ValueError(f"invalid hour {hour} for {period}")

    if period == "中午":
        if hour in (11, 12):
            return hour, 0
        if hour in (1, 2):
            return hour + 12, 0
        if hour in (13, 14):
            return hour, 0
        raise ValueError(f"invalid hour {hour} for 中午")

    if period == "下午":
        if hour == 12:
            return 12, 0
        if 1 <= hour <= 11:
            return hour + 12, 0
        if 13 <= hour <= 23:
            return hour, 0
        raise ValueError(f"invalid hour {hour} for 下午")

    if period in ("傍晚", "晚上", "晚间", "夜间"):
        if hour == 12:
            return 0, 1
        if 1 <= hour <= 11:
            return hour + 12, 0
        if 13 <= hour <= 23:
            return hour, 0
        raise ValueError(f"invalid hour {hour} for {period}")

    raise ValueError(f"unknown period: {period}")


def _parse_time_part(raw: str) -> tuple[int, int, int, int]:
    """Parse optional period + time expression into (H, M, S, day_rollover)."""
    s = raw.strip()
    m_p = re.match(rf"^({_PERIODS})\s*(.+)$", s)
    if m_p:
        period, rest = m_p.group(1), m_p.group(2).strip()
    else:
        period, rest = None, s

    # Colon format: HH:MM or HH:MM:SS
    m_col = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", rest)
    if m_col:
        h_raw = int(m_col.group(1))
        mi = int(m_col.group(2))
        sec = int(m_col.group(3) or 0)
    else:
        # Chinese clock format: X点 / X点整 / X点半 / X点Y分(Z秒) / X时Y分
        m_cn = re.fullmatch(
            rf"({_NUM_PAT})[点时](?:(半)|(整)|({_NUM_PAT})分(?:({_NUM_PAT})秒)?)?",
            rest,
        )
        if not m_cn:
            raise ValueError(f"invalid time expression: {raw!r}")
        h_raw = _parse_int(m_cn.group(1))
        if m_cn.group(2) is not None:
            mi, sec = 30, 0
        elif m_cn.group(3) is not None:
            mi, sec = 0, 0
        elif m_cn.group(4) is not None:
            mi = _parse_int(m_cn.group(4))
            sec = _parse_int(m_cn.group(5)) if m_cn.group(5) is not None else 0
        else:
            mi, sec = 0, 0

    if not (0 <= mi <= 59 and 0 <= sec <= 59):
        raise ValueError(f"minute/second out of range: {raw!r}")

    hh, rollover = _apply_period(period, h_raw)
    if not (0 <= hh <= 23):
        raise ValueError(f"resolved hour out of range: {hh}")
    return hh, mi, sec, rollover


def parse_time(text: str, now: dt.datetime) -> dt.datetime:
    """将网页中文时间文本解析为北京时间（UTC+8）aware datetime."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    s = _normalize(text)
    if not s:
        raise ValueError("empty time string")

    if _NO_TZ_CONVERT:
        now_base = now.replace(tzinfo=TZ_CN, microsecond=0)
    else:
        if now.tzinfo is None:
            now_cn = now.replace(tzinfo=TZ_CN)
        else:
            now_cn = now.astimezone(TZ_CN)
        now_base = now_cn.replace(microsecond=0)

    # 1. Relative times
    if s in ("刚刚", "刚才"):
        return now_base
    if s == "半小时前" and not _NO_FULLWIDTH_CN_NUM:
        return now_base - dt.timedelta(minutes=30)

    m = re.fullmatch(rf"({_NUM_PAT})秒前", s)
    if m:
        return now_base - dt.timedelta(seconds=_parse_int(m.group(1)))

    m = re.fullmatch(rf"({_NUM_PAT})分钟前", s)
    if m:
        return now_base - dt.timedelta(minutes=_parse_int(m.group(1)))

    m = re.fullmatch(rf"({_NUM_PAT})(?:个)?小时前", s)
    if m:
        return now_base - dt.timedelta(hours=_parse_int(m.group(1)))

    m = re.fullmatch(rf"({_NUM_PAT})天前", s)
    if m:
        n_days = _parse_int(m.group(1))
        if _REPLACE_DAY_BUG:
            return now_base.replace(day=now_base.day - n_days)
        return now_base - dt.timedelta(days=n_days)

    # 2. Day words: 今天 / 昨天 / 前天 (+ optional time)
    m = re.fullmatch(r"(今天|今日|昨天|昨日|前天)(?:\s*(.+))?", s)
    if m:
        offset = {"今天": 0, "今日": 0, "昨天": 1, "昨日": 1, "前天": 2}[m.group(1)]
        rest = (m.group(2) or "").strip()
        hh, mi, sec, rollover = _parse_time_part(rest) if rest else (0, 0, 0, 0)
        d = now_base.date() - dt.timedelta(days=offset) + dt.timedelta(days=rollover)
        return dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)

    # 3. Standalone Chinese period + time (implicitly today in Beijing time)
    if re.match(rf"^{_PERIODS}", s):
        hh, mi, sec, rollover = _parse_time_part(s)
        d = now_base.date() + dt.timedelta(days=rollover)
        return dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)

    # 4. Full date with explicit 4-digit year
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:\s+(.+))?", s)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        rest = (m.group(4) or "").strip()
        hh, mi, sec, rollover = _parse_time_part(rest) if rest else (0, 0, 0, 0)
        d = dt.date(y, mo, da) + dt.timedelta(days=rollover)
        return dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)

    m = re.fullmatch(rf"(\d{{4}})年({_NUM_PAT})月({_NUM_PAT})[日号](?:\s*(.+))?", s)
    if m:
        y, mo, da = int(m.group(1)), _parse_int(m.group(2)), _parse_int(m.group(3))
        rest = (m.group(4) or "").strip()
        hh, mi, sec, rollover = _parse_time_part(rest) if rest else (0, 0, 0, 0)
        d = dt.date(y, mo, da) + dt.timedelta(days=rollover)
        return dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)

    # 5. Missing-year date: MM-DD / M/D / M月D日(号)
    mo_da_rest: tuple[int, int, str] | None = None
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})(?:\s+(.+))?", s)
    if m:
        mo_da_rest = (int(m.group(1)), int(m.group(2)), (m.group(3) or "").strip())
    else:
        m = re.fullmatch(rf"({_NUM_PAT})月({_NUM_PAT})[日号](?:\s*(.+))?", s)
        if m:
            mo_da_rest = (_parse_int(m.group(1)), _parse_int(m.group(2)), (m.group(3) or "").strip())

    if mo_da_rest is not None:
        mo, da, rest = mo_da_rest
        hh, mi, sec, rollover = _parse_time_part(rest) if rest else (0, 0, 0, 0)
        if _WRONG_YEAR_INFER:
            d = dt.date(now_base.year, mo, da) + dt.timedelta(days=rollover)
            return dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)
        for delta_y in range(0, 9):
            y = now_base.year - delta_y
            try:
                base_d = dt.date(y, mo, da)
            except ValueError:
                continue
            d = base_d + dt.timedelta(days=rollover)
            cand = dt.datetime(d.year, d.month, d.day, hh, mi, sec, tzinfo=TZ_CN)
            if cand <= now_base:
                return cand
        raise ValueError(f"invalid calendar date: {text!r}")

    raise ValueError(f"无法解析时间: {text!r}")
'''


def build_parser_code(
    *,
    no_tz_convert: bool = False,
    wrong_year_infer: bool = False,
    noon_plus_12: bool = False,
    no_fullwidth_cn_num: bool = False,
    replace_day_bug: bool = False,
) -> str:
    code = PARSER_TEMPLATE
    code = code.replace("__NO_TZ_CONVERT__", repr(no_tz_convert))
    code = code.replace("__WRONG_YEAR_INFER__", repr(wrong_year_infer))
    code = code.replace("__NOON_PLUS_12__", repr(noon_plus_12))
    code = code.replace("__NO_FULLWIDTH_CN_NUM__", repr(no_fullwidth_cn_num))
    code = code.replace("__REPLACE_DAY_BUG__", repr(replace_day_bug))
    return code


def solve(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(), encoding="utf-8")
