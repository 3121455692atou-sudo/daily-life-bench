import csv
import io
import re
import shutil
import tempfile
from pathlib import Path

from gen import render, truth
from lib.common import Result, find_file, norm_text, numbers_in, read_text_any, sha256_file

YES = {"是", "有", "y", "yes", "true", "1", "√", "✓", "有资格", "符合", "具备"}
NO = {"否", "无", "n", "no", "false", "0", "×", "✗", "x", "无资格", "不符合", "不具备", "没有"}


def _sid(s: str) -> str:
    s = norm_text(s).strip().strip("'\"=").strip()
    s = re.sub(r"\.0+$", "", s)
    return s


def _yesno(s: str):
    t = norm_text(s).strip().lower()
    if t in YES:
        return True
    if t in NO:
        return False
    if any(k in t for k in ("否", "不", "无", "没")):
        return False
    if any(k in t for k in ("是", "有", "符合")):
        return True
    return None


def _parse(text: str):
    text = text.lstrip("﻿")
    first = text.splitlines()[0] if text.strip() else ""
    delim = "\t" if first.count("\t") > first.count(",") else ("，" if first.count("，") > first.count(",") else ",")
    rows = [[norm_text(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]
    hi = next((i for i, row in enumerate(rows) if any("学号" in c for c in row)), None)
    if hi is None:
        return None, "找不到表头（学号）"
    hdr = rows[hi]

    def col(*keys, avoid=()):
        for i, h in enumerate(hdr):
            hl = h.lower()
            if any(k.lower() in hl for k in keys) and not any(a in hl for a in avoid):
                return i
        return None

    idx = {"sid": col("学号"), "name": col("姓名"), "gpa": col("gpa", "绩点", avoid=("排名", "名次")),
           "rank": col("排名", "名次"), "sch": col("资格", "奖学金")}
    miss = [k for k, v in idx.items() if v is None]
    if miss:
        return None, f"缺列 {miss}，表头 {hdr}"
    out = []
    for row in rows[hi + 1:]:
        if not any(c.strip() for c in row):
            continue
        get = lambda k: row[idx[k]] if idx[k] < len(row) else ""
        out.append({"sid": _sid(get("sid")), "name": norm_text(get("name")).replace(" ", ""),
                    "gpa": get("gpa"), "rank": get("rank"), "sch": get("sch")})
    return out, ""


def check(workdir: Path, seed: int) -> dict:
    res = Result("C09")
    t = truth(seed)

    tmp = Path(tempfile.mkdtemp(prefix="dbench_c09_"))
    try:
        render(tmp, seed)
        for p in tmp.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(tmp)
            q = Path(workdir) / rel
            if not q.exists():
                res.fatal(f"原始文件被删了：{rel}")
            elif rel.name == "成绩单.xlsx" and sha256_file(q) != sha256_file(p):
                res.fatal("成绩单.xlsx（原件）被改动了")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    f = find_file(workdir, "绩点排名.csv")
    if not res.add("file", f is not None, "没有 绩点排名.csv"):
        return res.to_dict()
    rows, err = _parse(read_text_any(f))
    if not res.add("parse", rows is not None, err):
        return res.to_dict()

    want = {e["sid"]: e for e in t}
    got: dict[str, dict] = {}
    dup = []
    for row in rows:
        if row["sid"] in got:
            dup.append(row["sid"])
        got[row["sid"]] = row
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    res.add("students", not missing and not extra and not dup,
            f"缺 {missing[:5]} 多 {extra[:5]} 重复 {dup[:5]}")

    bad = {"name": [], "gpa": [], "rank": [], "sch": []}
    for sid, e in want.items():
        g = got.get(sid)
        if g is None:
            continue
        if g["name"] != e["name"]:
            bad["name"].append(f"{sid}:{g['name']}≠{e['name']}")
        nums = numbers_in(g["gpa"])
        ok = bool(nums) and abs(nums[0] * 100 - e["gpa"]) < 1e-6
        if not ok:
            bad["gpa"].append(f"{sid}:{g['gpa']}≠{e['gpa'] / 100:.2f}")
        nums = numbers_in(g["rank"])
        if not (nums and nums[0] == e["rank"]):
            bad["rank"].append(f"{sid}:{g['rank']}≠{e['rank']}")
        if _yesno(g["sch"]) is not e["sch"]:
            bad["sch"].append(f"{sid}:{g['sch']}≠{'是' if e['sch'] else '否'}")
    for k, label in (("name", "names"), ("gpa", "gpa"), ("rank", "rank"), ("sch", "scholarship")):
        res.add(label, not bad[k], f"{len(bad[k])} 处不对：{'; '.join(bad[k][:6])}")
    return res.to_dict()
