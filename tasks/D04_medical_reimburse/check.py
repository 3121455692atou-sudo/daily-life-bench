"""Grader for D04: 医保报销与大病二次报销核算."""
from __future__ import annotations

import csv
import io
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, labeled_value, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_d04_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _parse_amount(cell: str) -> float | None:
    s = norm_text(cell).replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(s)
    return nums[0] if nums else None


def _parse_csv(text: str):
    text = text.lstrip("\ufeff")
    non_empty = [ln for ln in text.splitlines() if ln.strip()]
    if not non_empty:
        return None, "报销.csv 为空"
    first = non_empty[0]
    delim = "\t" if first.count("\t") > first.count(",") else ("，" if first.count("，") > first.count(",") else ",")
    rows = [[norm_text(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]
    hi = next((i for i, r in enumerate(rows) if any("单据" in c for c in r)), None)
    if hi is None:
        return None, "找不到包含“单据号”的表头行"
    hdr = rows[hi]

    def col(*keys, avoid=()):
        for i, h in enumerate(hdr):
            hl = h.lower()
            if any(k in hl for k in keys) and not any(a in hl for a in avoid):
                return i
        return None

    idx = {
        "id": col("单据号", "单据编号", "单据"),
        "total": col("总费用", "总金额", "费用合计", "合计"),
        "compliant": col("合规费用", "合规", "纳入"),
        "basic": col("统筹报销", "基本统筹", "统筹支付", "报销"),
        "personal": col("个人支付", "个人自付", "个人负担", "自付"),
    }
    miss = [k for k, v in idx.items() if v is None]
    if miss:
        return None, f"缺列 {miss}，表头 {hdr}"

    out = []
    for r in rows[hi + 1:]:
        if not any(c.strip() for c in r):
            continue
        bid = norm_text(r[idx["id"]]).replace(" ", "") if idx["id"] < len(r) else ""
        if not bid or any(w in bid for w in ("合计", "总计", "小计", "汇总")):
            continue
        rec = {"id": bid}
        for k in ("total", "compliant", "basic", "personal"):
            c = r[idx[k]] if idx[k] < len(r) else ""
            rec[k] = _parse_amount(c)
        out.append(rec)
    return out, ""


def _labeled_amount(text: str, labels: list[str]) -> float | None:
    v = labeled_value(text, labels)
    if v is None:
        return None
    s = v.replace("¥", "").replace("￥", "").replace("元", "")
    nums = numbers_in(s)
    return nums[0] if nums else None


def check(workdir: Path, seed: int) -> dict:
    res = Result("D04")
    t = truth(seed)

    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:5]}")

    f_csv = find_file(workdir, "报销.csv")
    f_sum = find_file(workdir, "汇总.txt")
    res.add("file_csv", f_csv is not None, "没有 报销.csv")
    res.add("file_summary", f_sum is not None, "没有 汇总.txt")

    if f_csv is not None:
        rows, err = _parse_csv(read_text_any(f_csv))
        if res.add("parse_csv", rows is not None, err):
            want = t["rows"]
            got: dict[str, dict] = {}
            dups = []
            for r in rows:
                if r["id"] in got:
                    dups.append(r["id"])
                got[r["id"]] = r
            missing = sorted(set(want) - set(got))
            extra = sorted(set(got) - set(want))
            res.add(
                "bill_set",
                not missing and not extra and not dups,
                f"缺 {missing[:5]} 多 {extra[:5]} 重复 {dups[:5]}",
            )
            for field in ("total", "compliant", "basic", "personal"):
                bad = []
                for bid, exp in want.items():
                    g = got.get(bid)
                    if g is None or g[field] is None:
                        bad.append(f"{bid}:缺失")
                        continue
                    want_yuan = exp[field] / 100.0
                    if abs(g[field] - want_yuan) > 0.005:
                        bad.append(f"{bid}:{g[field]:.2f}!={want_yuan:.2f}")
                res.add(f"csv_{field}", not bad, "; ".join(bad[:5]))

    if f_sum is not None:
        text = read_text_any(f_sum)
        s = t["summary"]
        checks_sum = [
            ("sum_total", ["总费用", "全年总费用", "医疗总费用"], s["total"]),
            ("sum_basic", ["基本统筹合计", "基本医保统筹合计", "基本统筹", "统筹合计"], s["basic"]),
            ("sum_catastrophic", ["大病保险报销", "大病二次报销", "大病报销", "大病保险"], s["catastrophic"]),
            ("sum_final_self", ["个人最终自付", "最终个人自付", "最终自付", "全年个人最终自付"], s["final_self"]),
        ]
        for cid, labels, want_cents in checks_sum:
            got_v = _labeled_amount(text, labels)
            want_yuan = want_cents / 100.0
            ok = got_v is not None and abs(got_v - want_yuan) <= 0.005
            res.add(cid, ok, f"got {got_v!r}, want {want_yuan:.2f}")

    return res.to_dict()
