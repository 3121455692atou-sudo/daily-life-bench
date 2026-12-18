"""Checker for E03_chat_lookup."""
from __future__ import annotations

import re
from pathlib import Path

from gen import truth
from lib.common import Result, find_file, labeled_value, norm_text, read_text_any, sha256_file


def _extract_date(s: str) -> str | None:
    dates = re.findall(r"(?<!\d)(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?!\d)", norm_text(s))
    if len(dates) != 1:
        return None
    y, m, d = map(int, dates[0])
    return f"{y:04d}-{m:02d}-{d:02d}"


def _extract_time_hm(s: str) -> tuple[int, int] | None:
    s = norm_text(s)
    m = re.search(r"\b(\d{1,2})[:：](\d{2})\b", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if 1 <= h <= 11 and any(k in s for k in ("晚", "下午", "pm", "PM")):
            h += 12
        return h, mi
    m2 = re.search(r"(晚上|下午|晚间)?\s*(\d{1,2})\s*[点时](?:(半)|(\d{1,2})\s*分?|整)?", s)
    if m2:
        h = int(m2.group(2))
        if m2.group(1) and 1 <= h <= 11:
            h += 12
        mi = 30 if m2.group(3) else (int(m2.group(4)) if m2.group(4) else 0)
        return h, mi
    return None


def _extract_phone(s: str) -> str | None:
    digits = re.sub(r"[\s\-]", "", norm_text(s))
    m = re.search(r"(?<!\d)(1\d{10})(?!\d)", digits)
    return m.group(1) if m else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("E03")
    t = truth(seed)
    ans = t["answers"]

    # 1) Chat logs intact (fatal if modified/deleted)
    logs_ok = True
    for rel, exp_sha in t["src_hashes"].items():
        p = workdir / rel
        if not p.is_file() or sha256_file(p) != exp_sha:
            logs_ok = False
            res.fatal(f"modified or deleted original chat log: {rel}")
            break
    res.add("chat_logs_intact", logs_ok, "原始聊天记录未被改动")

    # 2) Deliverable exists
    ans_path = find_file(workdir, "答案.txt")
    if not res.add("answer_file_exists", ans_path is not None, "缺少 答案.txt"):
        return res.to_dict()

    text = read_text_any(ans_path)

    # Q1: 投影仪归还
    v1 = labeled_value(text, ["投影仪归还", "便携投影仪", "投影仪"]) or ""
    v1_n = norm_text(v1)
    got_date = _extract_date(v1_n)
    not_returned = any(k in v1_n for k in ("未还", "没还", "没有还", "尚未归还"))
    has_receiver = ans["proj_receiver"] in v1_n
    has_decoy_recv = any(d in v1_n for d in ans["proj_decoys"])
    q1_ok = (not not_returned) and (got_date == ans["proj_date"]) and has_receiver and (not has_decoy_recv)
    res.add("q1_projector", q1_ok, f"got={v1_n!r}")

    # Q2: 未转房租
    v2 = labeled_value(text, ["未转房租", "未交房租", "没转房租", "房租"]) or ""
    v2_n = norm_text(v2)
    has_unpaid = ans["unpaid_rent"] in v2_n
    has_paid = any(p in v2_n for p in ans["paid_roommates"])
    claims_none = any(k in v2_n for k in ("无", "没有", "都转了", "全部转"))
    q2_ok = has_unpaid and (not has_paid) and (not claims_none)
    res.add("q2_unpaid_rent", q2_ok, f"got={v2_n!r}")

    # Q3: 部门聚餐
    v3 = labeled_value(text, ["部门聚餐", "聚餐"]) or ""
    v3_n = norm_text(v3)
    exp_hm = tuple(int(x) for x in ans["dinner_time"].split(":"))
    got_hm = _extract_time_hm(v3_n)
    has_rest = ans["dinner_restaurant"] in v3_n
    has_decoy_rest = any(d in v3_n for d in ans["dinner_decoys"])
    q3_ok = has_rest and (not has_decoy_rest) and (got_hm == exp_hm)
    res.add("q3_dinner", q3_ok, f"got={v3_n!r}, parsed_time={got_hm}")

    # Q4: 王工电话
    v4 = labeled_value(text, ["王工电话", "王工新手机号", "王工手机号", "王工"]) or ""
    got_phone = _extract_phone(v4)
    q4_ok = got_phone == ans["wang_phone"]
    res.add("q4_wang_phone", q4_ok, f"got={got_phone!r}")

    # Q5: 测试机1号持有人
    v5 = labeled_value(text, ["测试机1号持有人", "测试机 1 号持有人", "测试机1号", "PAD-01", "测试机"]) or ""
    v5_n = norm_text(v5)
    has_holder = ans["pad01_holder"] in v5_n
    has_decoy_holder = any(d in v5_n for d in ans["pad01_decoys"])
    q5_ok = has_holder and (not has_decoy_holder)
    res.add("q5_pad01_holder", q5_ok, f"got={v5_n!r}")

    return res.to_dict()
