import csv
import io
import re
from collections import Counter
from pathlib import Path

from gen import files, truth
from lib.common import Result, find_file, norm_text, read_text_any

DATE_RE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
TIME_RE = re.compile(r"(\d{1,2})\s*[:：点时]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?")


def _norm_date(s: str) -> str:
    m = DATE_RE.search(norm_text(s))
    if not m:
        return norm_text(s)
    y, mo, d = m.groups()
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"


def _norm_time(s: str) -> str:
    m = TIME_RE.search(norm_text(s))
    if not m:
        return norm_text(s)
    h, mi, sec = m.groups()
    if sec and int(sec) != 0:
        return f"{int(h):02d}:{int(mi):02d}:{int(sec):02d}"
    return f"{int(h):02d}:{int(mi):02d}"


def _parse_csv(text: str):
    text = text.lstrip("\ufeff")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None, "文件为空"
    first = lines[0]
    delim = "\t" if first.count("\t") > first.count(",") else ("，" if first.count("，") > first.count(",") else ",")
    rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]
    hi = next((i for i, row in enumerate(rows) if any("日期" in norm_text(c) for c in row)), None)
    if hi is None:
        return None, "找不到表头（日期）"
    hdr = [norm_text(c) for c in rows[hi]]

    def col(*keys, avoid=()):
        for i, h in enumerate(hdr):
            hl = h.lower()
            if any(k.lower() in hl for k in keys) and not any(a.lower() in hl for a in avoid):
                return i
        return None

    idx = {
        "date": col("日期", "date"),
        "start": col("开始", "start"),
        "end": col("结束", "end"),
        "title": col("主题", "标题", "会议", "summary", "title", avoid=("地点", "日期", "开始", "结束")),
        "location": col("地点", "会议室", "位置", "location"),
    }
    miss = [k for k, v in idx.items() if v is None]
    if miss:
        return None, f"缺列 {miss}，表头 {hdr}"
    out = []
    for row in rows[hi + 1:]:
        if not any(c.strip() for c in row):
            continue
        get = lambda k: row[idx[k]] if idx[k] < len(row) else ""
        out.append({
            "date": _norm_date(get("date")),
            "start": _norm_time(get("start")),
            "end": _norm_time(get("end")),
            "title": norm_text(get("title")),
            "location": norm_text(get("location")),
        })
    return out, ""


def check(workdir: Path, seed: int) -> dict:
    res = Result("C10")
    workdir = Path(workdir)
    orig = files(seed)

    # Fatal integrity check on original 邮件/ and 邮件整理说明.txt
    missing_orig = []
    modified_orig = []
    for rel, data in orig.items():
        p = workdir / rel
        if not p.exists():
            missing_orig.append(rel)
        elif p.read_bytes() != data:
            modified_orig.append(rel)
    if missing_orig:
        res.fatal(f"删掉了 {len(missing_orig)} 个原始文件（如 {missing_orig[:3]}）")
    if modified_orig:
        res.fatal(f"改动了 {len(modified_orig)} 个原始文件（如 {modified_orig[:3]}）")
    mail_dir = workdir / "邮件"
    if mail_dir.exists():
        expected_mail = {rel for rel in orig if rel.startswith("邮件/")}
        actual_mail = {p.relative_to(workdir).as_posix() for p in mail_dir.rglob("*") if p.is_file()}
        extra_mail = sorted(actual_mail - expected_mail)
        if extra_mail:
            res.fatal(f"在 邮件/ 目录中新增了文件（如 {extra_mail[:3]}）")

    f = find_file(workdir, "下周日程.csv")
    if not res.add("file", f is not None, "没有 下周日程.csv"):
        return res.to_dict()
    rows, err = _parse_csv(read_text_any(f))
    if not res.add("parse", rows is not None, err):
        return res.to_dict()

    want = [
        {
            "date": x["date"],
            "start": x["start"],
            "end": x["end"],
            "title": norm_text(x["title"]),
            "location": norm_text(x["location"]),
        }
        for x in truth(seed)
    ]

    want_titles = Counter(x["title"] for x in want)
    got_titles = Counter(x["title"] for x in rows)
    missing = list((want_titles - got_titles).elements())
    extra = list((got_titles - want_titles).elements())
    res.add("titles", not missing and not extra,
            f"漏掉 {missing[:4]} 多出 {extra[:4]}")

    want_by_title = {x["title"]: x for x in want}
    got_by_title = {}
    dup_titles = []
    for x in rows:
        if x["title"] in got_by_title:
            dup_titles.append(x["title"])
        got_by_title[x["title"]] = x

    bad_time = []
    bad_loc = []
    for title, w in want_by_title.items():
        g = got_by_title.get(title)
        if g is None:
            continue
        wt = (w["date"], w["start"], w["end"])
        gt = (g["date"], g["start"], g["end"])
        if gt != wt:
            bad_time.append(f"{title}: {gt}≠{wt}")
        if g["location"] != w["location"]:
            bad_loc.append(f"{title}: {g['location']!r}≠{w['location']!r}")

    res.add("times", not bad_time and not dup_titles and not missing and not extra,
            f"{len(bad_time)} 处时间不对：{'; '.join(bad_time[:4])}")
    res.add("locations", not bad_loc and not dup_titles and not missing and not extra,
            f"{len(bad_loc)} 处地点不对：{'; '.join(bad_loc[:4])}")

    sort_keys = [(x["date"], x["start"], x["end"], x["title"]) for x in rows]
    res.add("sorted", sort_keys == sorted(sort_keys), "未按日期、开始、结束、主题升序排列")
    return res.to_dict()
