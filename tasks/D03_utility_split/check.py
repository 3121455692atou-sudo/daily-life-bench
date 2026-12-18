"""Grader for D03: 合租全年水电与网费结算."""
from __future__ import annotations

import csv
import io
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_d03_"))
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
        return None, "结算.csv 为空"
    first = non_empty[0]
    delim = "\t" if first.count("\t") > first.count(",") else ("，" if first.count("，") > first.count(",") else ",")
    rows = [[norm_text(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]
    hi = next((i for i, r in enumerate(rows) if any("姓名" in c or "室友" in c for c in r)), None)
    if hi is None:
        return None, "找不到包含“姓名”的表头行"
    hdr = rows[hi]

    def col(*keys, avoid=()):
        for i, h in enumerate(hdr):
            hl = h.lower()
            if any(k in hl for k in keys) and not any(a in hl for a in avoid):
                return i
        return None

    idx = {
        "name": col("姓名", "室友", "名字"),
        "elec": col("电费", "电"),
        "water": col("水费", "水"),
        "broadband": col("网费", "宽带"),
        "prepaid": col("已预付", "预付", "已付", "垫付"),
        "net": col("应补退", "补退", "差额", "结余", "应付"),
    }
    miss = [k for k, v in idx.items() if v is None]
    if miss:
        return None, f"缺列 {miss}，表头 {hdr}"

    out = []
    for r in rows[hi + 1:]:
        if not any(c.strip() for c in r):
            continue
        name = norm_text(r[idx["name"]]).replace(" ", "") if idx["name"] < len(r) else ""
        if not name or any(w in name for w in ("合计", "总计", "小计", "汇总")):
            continue
        rec = {"name": name}
        for k in ("elec", "water", "broadband", "prepaid", "net"):
            c = r[idx[k]] if idx[k] < len(r) else ""
            rec[k] = _parse_amount(c)
        out.append(rec)
    return out, ""


def check(workdir: Path, seed: int) -> dict:
    res = Result("D03")
    t = truth(seed)

    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:5]}")

    f = find_file(workdir, "结算.csv")
    if not res.add("file", f is not None, "没有 结算.csv"):
        return res.to_dict()

    rows, err = _parse_csv(read_text_any(f))
    if not res.add("parse", rows is not None, err):
        return res.to_dict()

    want = t["rows"]
    got: dict[str, dict] = {}
    dups = []
    for r in rows:
        if r["name"] in got:
            dups.append(r["name"])
        got[r["name"]] = r

    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    res.add(
        "roommates",
        not missing and not extra and not dups,
        f"缺 {missing} 多 {extra} 重复 {dups}",
    )

    for field in ("elec", "water", "broadband", "prepaid", "net"):
        bad = []
        for name, exp in want.items():
            g = got.get(name)
            if g is None or g[field] is None:
                bad.append(f"{name}:缺失")
                continue
            want_yuan = exp[field] / 100.0
            if abs(g[field] - want_yuan) > 0.005:
                bad.append(f"{name}:{g[field]:.2f}!={want_yuan:.2f}")
        res.add(field, not bad, "; ".join(bad[:6]))

    return res.to_dict()
