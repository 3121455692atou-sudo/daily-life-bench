"""Reference solution: reads only the workdir files (成绩单.xlsx + the rules), like a person would."""
from __future__ import annotations

import math
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

from lib.xlsx import read_xlsx, ref_to_rc

FIVE = {"优秀": 95, "良好": 85, "中等": 75, "及格": 65, "不及格": 0}
BANDS = [(90, "4.0"), (85, "3.7"), (82, "3.3"), (78, "3.0"), (75, "2.7"), (72, "2.3"), (68, "2.0"), (64, "1.5"), (60, "1.0")]


def gp(score: int) -> Fraction:
    for lo, g in BANDS:
        if score >= lo:
            return Fraction(g)
    return Fraction(0)


def to_int(v, how: str) -> int:
    d = Decimal(str(v).strip())
    if how == "banker":
        return int(round(float(d)))
    if how == "floor":
        return math.floor(d)
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def load_records(workdir: Path) -> list[dict]:
    sh = read_xlsx(workdir / "成绩单.xlsx").first
    grid = {k: c.value for k, c in sh.cells.items()}
    for m in sh.merged:                      # merged 学号/姓名/班级 blocks: copy the anchor value down
        a, b = m.split(":")
        (r1, c1), (r2, c2) = ref_to_rc(a), ref_to_rc(b)
        v = grid.get((r1, c1))
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                grid[(rr, cc)] = v
    hdr = next(r for r in range(1, sh.max_row + 1)
               if any(str(grid.get((r, c), "")).strip() == "学号" for c in range(1, sh.max_col + 1)))
    cols = {str(grid[(hdr, c)]).strip(): c for c in range(1, sh.max_col + 1) if grid.get((hdr, c)) is not None}
    out = []
    for r in range(hdr + 1, sh.max_row + 1):
        rec = {k: grid.get((r, c)) for k, c in cols.items()}
        if rec.get("学号") in (None, ""):
            continue
        rec = {k: ("" if v is None else str(v).strip()) for k, v in rec.items()}
        rec["_hidden"] = r in sh.hidden_rows
        out.append(rec)
    return out


def student_gpa(recs: list[dict], o: dict) -> tuple[Fraction, bool]:
    how = "banker" if o.get("banker_round") else "floor" if o.get("no_round") else "half"
    courses: dict[str, dict] = {}
    fail = False
    for x in recs:                           # file order = semester, course code, attempt
        if x["_hidden"] and not o.get("include_hidden"):
            continue                         # 更正前的旧记录
        note, s = x["备注"], x["成绩"]
        if "免修" in note and not o.get("include_exempt"):
            continue
        if s == "缓考":
            continue
        c = courses.setdefault(x["课程代码"], {"credit": Fraction(x["学分"]), "nature": x["课程性质"],
                                             "effs": [], "pf_fail": False})
        if x["考核方式"] == "二级制" or s in ("通过", "不通过"):
            bad = s == "不通过"
            fail |= bad
            c["pf_fail"] |= bad
            if o.get("pf_counted"):
                c["effs"].append(0 if bad else 65)
            continue
        if s == "缺考":
            val = 0
        elif s in FIVE:
            val = FIVE[s]
        else:
            val = to_int(s, how)
        if val < 60:
            fail = True
        defer = x["考试性质"] == "补考" and "缓考" in note
        makeup = x["考试性质"] == "补考" and (not defer or o.get("deferred_as_makeup"))
        eff = 60 if (makeup and val >= 60 and not o.get("makeup_actual")) else val
        c["effs"].append(eff)
    graded = []
    for c in courses.values():
        if c["effs"]:
            eff = c["effs"][-1] if o.get("retake_last") else max(c["effs"])
            graded.append((gp(eff), c["credit"], c["nature"], eff))
    if o.get("scholar_final"):
        fail = any(g[3] < 60 for g in graded) or any(c["pf_fail"] for c in courses.values())
    use = [g for g in graded if g[2] != "公共选修"]
    elec = sorted((g for g in graded if g[2] == "公共选修"), key=lambda g: -g[0])
    if o.get("no_cap"):
        use += elec
    else:
        tot = Fraction(0)
        for g in elec:
            if tot + g[1] <= 4:
                use.append(g)
                tot += g[1]
    num = sum((g[0] * g[1] for g in use), Fraction(0))
    den = sum((g[1] for g in use), Fraction(0))
    return num / den, fail


def solve_impl(workdir: Path, seed: int, **o) -> None:
    recs = load_records(workdir)
    if not o.get("other_class"):
        cls = Counter(c for c, _ in {(x["班级"], x["学号"]) for x in recs}).most_common(1)[0][0]
        recs = [x for x in recs if x["班级"] == cls]
    groups: dict[str, dict] = {}
    for x in recs:
        key = x["姓名"] if o.get("group_by_name") else x["学号"]
        groups.setdefault(key, {"sid": x["学号"], "name": x["姓名"], "recs": []})["recs"].append(x)
    res = []
    for g in groups.values():
        raw, fail = student_gpa(g["recs"], o)
        shown = math.floor(raw * 100 + Fraction(1, 2)) if o.get("round_gpa") else math.floor(raw * 100)
        res.append({**g, "raw": raw, "gpa": shown, "fail": fail})
    key = (lambda e: e["raw"]) if o.get("rank_raw") else (lambda e: e["gpa"])
    distinct = sorted({key(e) for e in res}, reverse=True)
    for e in res:
        e["rank"] = distinct.index(key(e)) + 1 if o.get("dense_rank") else 1 + sum(key(q) > key(e) for q in res)
        e["sch"] = e["gpa"] >= 330 and not e["fail"]
    res.sort(key=lambda e: (e["rank"], e["sid"]))
    lines = ["学号,姓名,GPA,排名,奖学金资格"]
    for e in res:
        lines.append(f"{e['sid']},{e['name']},{e['gpa'] // 100}.{e['gpa'] % 100:02d},{e['rank']},{'是' if e['sch'] else '否'}")
    (workdir / "绩点排名.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
