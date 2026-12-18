"""Grader for D07: family train itinerary optimization."""
from __future__ import annotations

import re
from pathlib import Path

from gen import STATION_CITY, expected_hashes, truth
from lib.common import Result, find_file, labeled_value, norm_text, numbers_in, read_text_any, sha256_file


def _build_station_regex() -> tuple[re.Pattern, dict[str, str]]:
    """Match full station names (with '站') or unambiguous stripped aliases (without matching city names)."""
    alias_to_canon: dict[str, str] = {}
    tokens: list[str] = []
    # Sort canonical names longest first
    canon_names = sorted(STATION_CITY.keys(), key=len, reverse=True)
    for st in canon_names:
        alias_to_canon[st] = st
        tokens.append(re.escape(st))
    # Add stripped aliases (without trailing '站'), guarded against matching city names or longer directional prefixes
    stripped = sorted((st[:-1] for st in canon_names if st.endswith("站")), key=len, reverse=True)
    for bare in stripped:
        canon = bare + "站"
        alias_to_canon[bare] = canon
        tokens.append(re.escape(bare) + r"(?![市站东南西北])")
    return re.compile("|".join(tokens)), alias_to_canon


_STATION_RE, _STATION_MAP = _build_station_regex()
_TRAIN_RE = re.compile(r"\b([GDTZK]\d{2,4})\b", re.IGNORECASE)
_TIME_RE = re.compile(r"(?<!\d)(\d{1,2}:\d{2})(?!\d)")
_SEAT_RE = re.compile(r"(二等座|一等座|硬卧|软卧)")
_SEG_HEAD_RE = re.compile(r"^(?:[-*•>]\s*)?(?:段\s*\d+|第\s*[一二三\d]\s*段|行程\s*\d+)\s*[:：]?")


def _norm_hm(s: str) -> str:
    h, m = s.split(":")
    return f"{int(h):02d}:{int(m):02d}"


def _parse_segments(text: str) -> list[dict]:
    segs: list[dict] = []
    for raw_ln in text.splitlines():
        ln = norm_text(raw_ln)
        if not ln:
            continue
        if any(ln.startswith(p) for p in ("购票说明", "总票价", "总价", "合计", "备注", "说明", "#")):
            continue
        is_seg = bool(_SEG_HEAD_RE.match(ln)) or (
            bool(_TRAIN_RE.search(ln)) and any(sep in ln for sep in ("->", "→", "=>", "至", "到", "|"))
        )
        if not is_seg:
            continue

        body = _SEG_HEAD_RE.sub("", ln).strip()
        m_tr = _TRAIN_RE.search(body)
        train = m_tr.group(1).upper() if m_tr else None

        times = [_norm_hm(m.group(1)) for m in _TIME_RE.finditer(body)]
        dep = times[0] if len(times) >= 2 else None
        arr = times[1] if len(times) >= 2 else None

        stations = [_STATION_MAP[m.group(0)] for m in _STATION_RE.finditer(body)]
        st_from = stations[0] if len(stations) >= 2 else None
        st_to = stations[1] if len(stations) >= 2 else None

        m_seat = _SEAT_RE.search(body)
        seat = m_seat.group(1) if m_seat else None

        has_plus1 = bool(re.search(r"\+\s*1|次日", body))

        segs.append({
            "train": train,
            "from": st_from,
            "to": st_to,
            "dep": dep,
            "arr": arr,
            "seat": seat,
            "has_plus1": has_plus1,
            "raw": raw_ln.strip(),
        })
    return segs


def _tickets(text: str, age: int) -> bool:
    """Check the requested per-leg ticket allocation, independent of the fare."""
    note = norm_text(labeled_value(text, ["购票说明"]) or "")
    note = re.sub(r"\s+", "", note.translate(str.maketrans("一二两三", "1223")))
    adult = r"(?:全价成人票|成人全价票|全价票|成人票|大人票)"
    child = r"(?:儿童优惠票|儿童半价票|儿童票|半价儿童票|儿童优惠车票)"
    def counts(kind):
        return [int(a or b) for a,b in re.findall(
            rf"(?<!\d)(\d+)张?{kind}|{kind}(?:[xX×*:=])?(\d+)张", note)]
    adults, children = counts(adult), counts(child)
    # Don't interpret "不符合免费不占座条件" as a free-ticket recommendation.
    note = re.sub(r"(?:不符合|不满足|不适用|不能享受|不能|不再|并非|不是)(?:儿童|孩子|小孩)?(?:免费|免票)(?:不占座)?(?:条件)?", "", note)
    free = any(x in note for x in ("免费不占座", "免票不占座", "免费儿童不占座", "免票儿童不占座",
                                    "儿童免费", "小孩免费", "儿童免票", "孩子免票", "无需购票"))
    if not adults or set(adults) != {3 if age >= 14 else 2}:
        return False
    if age < 6:
        return free and "不占座" in note and not children
    if age >= 14:
        return not free and not children
    return set(children) == {1} and not free


def check(workdir: Path, seed: int) -> dict:
    res = Result("D07")
    t = truth(seed)

    # 1. Original files must remain completely untouched
    for rel, want_sha in expected_hashes(seed).items():
        p = workdir / rel
        if not p.exists():
            res.fatal(f"原始文件被删除: {rel}")
        elif sha256_file(p) != want_sha:
            res.fatal(f"原始文件被修改: {rel}")

    # 2. Deliverable file exists
    f = find_file(workdir, "行程.txt")
    if not res.add("file", f is not None, "缺少 行程.txt"):
        return res.to_dict()

    text = read_text_any(f)
    want_legs = t["legs"]
    res.add("ticket_policy", _tickets(text, t["child_age"]), "未说明或写错成人票数量及孩子的购票方式")

    # 3. Parse segments
    got_segs = _parse_segments(text)
    if res.add("leg_count", len(got_segs) == len(want_legs), f"期望 {len(want_legs)} 段，实际解析到 {len(got_segs)} 段"):
        for idx, (got, want) in enumerate(zip(got_segs, want_legs), 1):
            ok_train = got["train"] == want["train"]
            ok_stations = (got["from"] == want["from"]) and (got["to"] == want["to"])
            ok_times = (got["dep"] == want["dep"]) and (got["arr"] == want["arr"]) and (not got["has_plus1"])
            ok_seat = got["seat"] == want["seat"]

            res.add(
                f"leg{idx}_train",
                ok_train,
                f"期望 {want['train']}，实际 {got['train']!r}",
            )
            res.add(
                f"leg{idx}_stations",
                ok_stations,
                f"期望 {want['from']}->{want['to']}，实际 {got['from']}->{got['to']}",
            )
            res.add(
                f"leg{idx}_times",
                ok_times,
                f"期望 {want['dep']}->{want['arr']}，实际 {got['dep']}->{got['arr']}",
            )
            res.add(
                f"leg{idx}_seat",
                ok_seat,
                f"期望 {want['seat']}，实际 {got['seat']!r}",
            )

    # 4. Total fare check (exact to 0.01 yuan -> tol 0.005)
    v_fare = labeled_value(text, ["总票价", "总价", "合计票价", "总费用"]) or ""
    nums = numbers_in(v_fare.replace("¥", "").replace("￥", "").replace("元", ""))
    got_fare = nums[0] if nums else None
    want_fare = t["total_yuan"]
    res.add(
        "total_fare",
        got_fare is not None and abs(got_fare - want_fare) <= 0.005,
        f"期望 {want_fare:.2f}，实际 {got_fare!r}",
    )

    return res.to_dict()
