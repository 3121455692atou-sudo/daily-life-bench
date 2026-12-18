"""Generator for C09: class GPA ranking from a messy 教务 export.

Truth is computed from the generated attempt records and their construction tags (`kind`),
never from the rendered files. `evaluate(..., flags)` also reproduces the common wrong
methods so the generator can guarantee that every one of them changes the answer.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path

from lib.common import rng, write
from lib.xlsx import C, Sheet, write_xlsx

SEM1, SEM2 = "2025-2026-1", "2025-2026-2"
CLASS = "2024级信息管理1班"
OTHER_CLASS = "2023级信息管理2班"

# code, name, semester, nature, credit, assessment, grading
COURSES = [
    ("IM2101", "数据结构", SEM1, "必修", 4.0, "考试", "百分"),
    ("MA2103", "概率论与数理统计", SEM1, "必修", 3.0, "考试", "百分"),
    ("IM2105", "管理学原理", SEM1, "必修", 2.5, "考试", "百分"),
    ("EN2101", "大学英语（三）", SEM1, "必修", 2.0, "考试", "百分"),
    ("IM2107", "会计学基础", SEM1, "必修", 3.0, "考试", "百分"),
    ("PE2101", "体育（三）", SEM1, "必修", 1.0, "考查", "五级"),
    ("GE2101", "劳动教育", SEM1, "必修", 1.0, "二级制", "二级"),
    ("IM2131", "Python程序设计", SEM1, "专业选修", 2.0, "考查", "百分"),
    ("IM2202", "数据库原理", SEM2, "必修", 3.5, "考试", "百分"),
    ("IM2204", "运筹学", SEM2, "必修", 3.0, "考试", "百分"),
    ("IM2206", "信息系统分析与设计", SEM2, "必修", 3.0, "考试", "百分"),
    ("EN2102", "大学英语（四）", SEM2, "必修", 2.0, "考试", "百分"),
    ("EC2201", "经济学原理", SEM2, "必修", 3.0, "考试", "百分"),
    ("PE2102", "体育（四）", SEM2, "必修", 1.0, "考查", "五级"),
    ("GE2202", "职业发展与就业指导", SEM2, "必修", 1.0, "二级制", "二级"),
    ("IM2232", "数据可视化", SEM2, "专业选修", 2.0, "考查", "五级"),
]
ELECTIVES = [
    ("GX1003", "影视作品赏析", SEM1, "公共选修", 2.0, "考查", "五级"),
    ("GX1011", "古典诗词鉴赏", SEM1, "公共选修", 2.0, "考查", "百分"),
    ("GX1020", "天文学漫谈", SEM1, "公共选修", 2.0, "考查", "五级"),
    ("GX1034", "摄影基础", SEM2, "公共选修", 2.0, "考查", "百分"),
    ("GX1042", "心理学与生活", SEM2, "公共选修", 2.0, "考查", "五级"),
    ("GX1057", "创新创业基础", SEM2, "公共选修", 2.0, "考查", "百分"),
    ("GX1065", "茶文化与茶艺", SEM2, "公共选修", 2.0, "考查", "五级"),
]
BY_CODE = {c[0]: c for c in COURSES + ELECTIVES}
EXAM_SEM1 = ["IM2101", "MA2103", "IM2105", "IM2107"]
EXAM_ALL = EXAM_SEM1 + ["IM2202", "IM2204", "IM2206", "EC2201"]

FIVE = {"优秀": 95, "良好": 85, "中等": 75, "及格": 65, "不及格": 0}
BANDS = [(90, "4.0"), (85, "3.7"), (82, "3.3"), (78, "3.0"), (75, "2.7"), (72, "2.3"), (68, "2.0"), (64, "1.5"), (60, "1.0")]
EDGE_FLOORS = {59, 63, 67, 71, 74, 77, 81, 84, 89}   # x.5 here changes band depending on rounding
THRESHOLD = 330                                       # GPA 3.30, in hundredths
CAP = Fraction(4)

SURNAMES = list("王李张刘陈杨黄赵周吴徐孙马胡朱郭何罗高林郑梁谢宋唐许韩冯邓曹彭曾肖田董潘袁蔡蒋余杜叶程魏苏吕丁任卢姚沈钟姜崔谭陆范汪廖石金贾夏韦方邹熊白孟秦邱侯江尹薛段雷黎史陶贺毛郝顾龚邵万钱戴严莫孔向常汤")
GIVEN = list("子涵浩宇欣怡梓轩雨萱思彤诺晨曦佳琪俊杰文博嘉若汐天佑泽明远书瑶可馨昊然安皓语桐依沐阳星辰煜婧逸凡铭悦航睿妍楠芮霖奕璇")

VARIANTS = ["retake_last", "makeup_actual", "pf_counted", "no_cap", "round_gpa", "dense_rank", "rank_raw",
            "scholar_final", "include_hidden", "banker_round", "no_round", "deferred_as_makeup",
            "include_exempt", "other_class", "group_by_name"]


def gp(score: int) -> Fraction:
    for lo, g in BANDS:
        if score >= lo:
            return Fraction(g)
    return Fraction(0)


def band(score: int) -> tuple[int, int]:
    for i, (lo, _) in enumerate(BANDS):
        if score >= lo:
            hi = 99 if i == 0 else BANDS[i - 1][0] - 1
            return lo, hi
    return 40, 59


def half_up(v) -> int:
    return int(Decimal(str(v)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def five_of(s: float) -> str:
    return "优秀" if s >= 90 else "良好" if s >= 80 else "中等" if s >= 70 else "及格"


# ---------------------------------------------------------------- construction

def mk(code: str, score, kind: str = "normal", mode: str = "初修", exam: str = "正常", note: str = "",
       sem: str | None = None, hidden: bool = False, seq: int = 0) -> dict:
    c = BY_CODE[code]
    return {"sem": sem or c[2], "code": code, "cname": c[1], "nature": c[3], "credit": c[4], "assess": c[5],
            "mode": mode, "exam": exam, "score": score, "note": note, "hidden": hidden, "kind": kind, "seq": seq}


def rand_score(r, mu: float, allow_half: bool = True):
    s = max(61, min(99, int(round(r.gauss(mu, 5.5)))))
    if allow_half and r.random() < 0.1 and s not in EDGE_FLOORS:
        return s + 0.5
    return s


def graded_score(r, mu: float, grading: str):
    if grading == "二级":
        return "通过"
    if grading == "五级":
        return five_of(rand_score(r, mu, False))
    return rand_score(r, mu)


def base_rows(r, mu: float, electives: list[str]) -> list[dict]:
    rows = []
    for c in COURSES:
        rows.append(mk(c[0], graded_score(r, mu, c[6]), kind="pf" if c[6] == "二级" else "normal"))
    for code in electives:
        rows.append(mk(code, graded_score(r, mu, BY_CODE[code][6])))
    return rows


def find(rows: list[dict], code: str) -> dict:
    return next(x for x in rows if x["code"] == code and x["kind"] in ("normal", "pf"))


def order_key(x: dict):
    return (x["sem"], x["code"], x["seq"])


def _attempt(seed: int, k: int) -> dict | None:
    r = rng(seed, f"gen{k}")
    n = r.randint(28, 33)
    roles = ["sch1", "sch2", "p595", "defer", "brush", "retake2", "absent", "hidden", "h845", "h745",
             "exempt", "cap1", "cap2", "makeup1", "makeup2", "tieA", "tieB", "ntA", "ntB"]
    roles += ["plain"] * (n - len(roles))
    elec_codes = [c[0] for c in ELECTIVES]
    studs = []
    for role in roles:
        if role in ("sch1", "sch2", "p595"):
            mu = r.uniform(89, 95)
        elif role == "defer":
            mu = r.uniform(83, 92)
        elif role == "exempt":
            mu = r.uniform(66, 76)
        elif role in ("tieA", "ntA"):
            mu = r.uniform(73, 84)
        elif role in ("cap1", "cap2"):
            mu = r.uniform(76, 92)
        else:
            mu = r.uniform(65, 93)
        n_el = 3 if role in ("cap1", "cap2") else r.choice([1, 2, 2])
        els = sorted(r.sample(elec_codes, n_el), key=lambda c: (BY_CODE[c][2], c))
        rows = base_rows(r, mu, els)
        studs.append({"role": role, "mu": mu, "rows": rows})
    S = {s["role"]: s for s in studs if s["role"] != "plain"}

    def plant_makeup(st, code, lo=38, hi=57):
        x = find(st["rows"], code)
        x["score"] = r.randint(lo, hi)
        st["rows"].append(mk(code, r.randint(66, 88), kind="makeup", exam="补考", seq=1))

    plant_makeup(S["sch1"], r.choice(EXAM_ALL))
    plant_makeup(S["makeup1"], r.choice(EXAM_ALL))
    plant_makeup(S["makeup2"], r.choice(EXAM_ALL))

    find(S["sch2"]["rows"], r.choice(["GE2101", "GE2202"]))["score"] = "不通过"

    code = r.choice(EXAM_ALL)
    find(S["p595"]["rows"], code)["score"] = 59.5

    code = r.choice(EXAM_ALL)
    x = find(S["defer"]["rows"], code)
    x.update(score="缓考", kind="defer_orig", note="缓考（已审批）")
    S["defer"]["rows"].append(mk(code, r.randint(84, 96), kind="defer", exam="补考", note="缓考", seq=1))

    code = r.choice(EXAM_SEM1)
    x = find(S["brush"]["rows"], code)
    if r.random() < 0.5:
        x["score"], again = r.randint(68, 71), r.randint(60, 63)
    else:
        x["score"], again = r.randint(75, 77), r.randint(64, 67)
    S["brush"]["rows"].append(mk(code, again, kind="retake", mode="重修", sem=SEM2, note="已及格，申请重修提高成绩"))

    code = r.choice(EXAM_SEM1)
    find(S["retake2"]["rows"], code)["score"] = r.randint(48, 56)
    S["retake2"]["rows"].append(mk(code, r.randint(72, 82), kind="makeup", exam="补考", seq=1))
    S["retake2"]["rows"].append(mk(code, r.randint(52, 58), kind="retake", mode="重修", sem=SEM2,
                                   note="已及格，申请重修提高成绩"))

    code = r.choice(EXAM_SEM1)
    x = find(S["absent"]["rows"], code)
    x.update(score="缺考", kind="absent", note="缺考（未办缓考手续，不能参加补考）")
    S["absent"]["rows"].append(mk(code, r.randint(66, 84), kind="retake", mode="重修", sem=SEM2))

    code = r.choice([c for c in EXAM_ALL if BY_CODE[c][4] >= 3])
    x = find(S["hidden"]["rows"], code)
    while True:
        cor = r.randint(70, 84)
        old = r.randint(cor + 5, min(cor + 14, 97))
        if gp(old) > gp(cor):
            break
    x.update(score=old, kind="old", hidden=True, seq=0)
    S["hidden"]["rows"].append(mk(code, cor, note="成绩更正（原登分错误）", seq=1))

    find(S["h845"]["rows"], r.choice(EXAM_ALL))["score"] = 84.5
    find(S["h745"]["rows"], r.choice(EXAM_ALL))["score"] = 74.5

    v = r.choice([85, 90])
    for code in ("EN2101", "EN2102"):
        find(S["exempt"]["rows"], code).update(score=v, kind="exempt", note="免修（英语水平考试认定）")

    for role in ("cap1", "cap2"):
        els = [x for x in S[role]["rows"] if x["nature"] == "公共选修"]
        low = els[0]
        low["score"] = "及格" if BY_CODE[low["code"]][6] == "五级" else r.randint(61, 66)
        for x in els[1:]:
            if BY_CODE[x["code"]][6] == "五级":
                x["score"] = r.choice(["优秀", "良好"])
            else:
                x["score"] = r.randint(80, 97)

    # exact tie: B mirrors A band by band
    rowsB = []
    for x in S["tieA"]["rows"]:
        y = dict(x)
        s = x["score"]
        if not isinstance(s, str):
            lo, hi = band(half_up(s))
            y["score"] = r.randint(max(lo, 61), hi)
        rowsB.append(y)
    S["tieB"]["rows"] = rowsB

    # near tie: same GPA after truncation, different raw GPA
    rawA, _ = student_eval(S["ntA"]["rows"], frozenset())
    target = math.floor(rawA * 100)
    for _ in range(6000):
        els = sorted(r.sample(elec_codes, r.choice([1, 2])), key=lambda c: (BY_CODE[c][2], c))
        rows = base_rows(r, S["ntA"]["mu"] + r.uniform(-2, 2), els)
        raw, _ = student_eval(rows, frozenset())
        if math.floor(raw * 100) == target and raw != rawA:
            S["ntB"]["rows"] = rows
            break
    else:
        return None

    # ids & names
    r.shuffle(studs)
    nums = sorted(r.sample(range(1, 40), n))
    names: list[str] = []
    while len(names) < n:
        nm = r.choice(SURNAMES) + "".join(r.sample(GIVEN, r.choice([1, 2, 2])))
        if nm not in names:
            names.append(nm)
    i, j = sorted(r.sample(range(n), 2))
    names[j] = names[i]
    for st, num, nm in zip(studs, nums, names):
        st.update(sid=f"20241501{num:02d}", name=nm, cls=CLASS)
    studs.sort(key=lambda s: s["sid"])

    intruders = []
    for m, num in enumerate(sorted(r.sample(range(1, 40), r.randint(2, 3)))):
        nm = r.choice(SURNAMES) + "".join(r.sample(GIVEN, 2))
        rows = []
        for code in sorted(r.sample(EXAM_ALL, r.randint(1, 2))):
            rows.append(mk(code, r.randint(61, 88), kind="retake", mode="重修", note="随班重修"))
        intruders.append({"role": "intruder", "sid": f"20231502{num:02d}", "name": nm, "cls": OTHER_CLASS,
                          "rows": rows})
    return {"students": studs, "intruders": intruders}


# ---------------------------------------------------------------- evaluation

def _int_score(v, how: str) -> int:
    if how == "banker":
        return int(round(float(v)))
    if how == "floor":
        return math.floor(Fraction(str(v)))
    return half_up(v)


def student_eval(rows: list[dict], flags=frozenset()) -> tuple[Fraction, bool]:
    how = "banker" if "banker_round" in flags else "floor" if "no_round" in flags else "half"
    courses: dict[str, dict] = {}
    fail = False
    for x in sorted(rows, key=order_key):
        k = x["kind"]
        if k == "old" and "include_hidden" not in flags:
            continue
        if k == "exempt" and "include_exempt" not in flags:
            continue
        if k == "defer_orig":
            continue
        c = courses.setdefault(x["code"], {"credit": Fraction(str(x["credit"])), "nature": x["nature"],
                                           "effs": [], "pf_fail": False})
        if k == "pf":
            bad = x["score"] == "不通过"
            fail |= bad
            c["pf_fail"] |= bad
            if "pf_counted" in flags:
                c["effs"].append(0 if bad else 65)
            continue
        s = x["score"]
        if k == "absent":
            val = 0
        elif isinstance(s, str):
            val = FIVE[s]
        else:
            val = _int_score(s, how)
        if val < 60:
            fail = True
        makeup = k == "makeup" or (k == "defer" and "deferred_as_makeup" in flags)
        eff = 60 if (makeup and val >= 60 and "makeup_actual" not in flags) else val
        c["effs"].append(eff)
    graded = []
    for c in courses.values():
        if not c["effs"]:
            continue
        eff = c["effs"][-1] if "retake_last" in flags else max(c["effs"])
        graded.append((gp(eff), c["credit"], c["nature"], eff))
    if "scholar_final" in flags:
        fail = any(g[3] < 60 for g in graded) or any(c["pf_fail"] for c in courses.values())
    elec = [g for g in graded if g[2] == "公共选修"]
    use = [g for g in graded if g[2] != "公共选修"]
    if "no_cap" not in flags:
        tot = Fraction(0)
        for g in sorted(elec, key=lambda g: -g[0]):
            if tot + g[1] <= CAP:
                use.append(g)
                tot += g[1]
    else:
        use += elec
    num = sum((g[0] * g[1] for g in use), Fraction(0))
    den = sum((g[1] for g in use), Fraction(0))
    return num / den, fail


def evaluate(d: dict, flags=frozenset()) -> list[tuple]:
    flags = frozenset(flags)
    pool = list(d["students"]) + (list(d["intruders"]) if "other_class" in flags else [])
    groups: dict[str, dict] = {}
    for st in pool:
        key = st["name"] if "group_by_name" in flags else st["sid"]
        g = groups.setdefault(key, {"sid": st["sid"], "name": st["name"], "rows": []})
        g["rows"] = g["rows"] + st["rows"]
    res = []
    for g in groups.values():
        raw, fail = student_eval(g["rows"], flags)
        # truncation per the rules; the round_gpa variant does exact half-up instead
        shown = math.floor(raw * 100 + Fraction(1, 2)) if "round_gpa" in flags else math.floor(raw * 100)
        res.append({"sid": g["sid"], "name": g["name"], "raw": raw, "gpa": shown, "fail": fail})
    key = (lambda e: e["raw"]) if "rank_raw" in flags else (lambda e: e["gpa"])
    vals = sorted({key(e) for e in res}, reverse=True)
    for e in res:
        if "dense_rank" in flags:
            e["rank"] = vals.index(key(e)) + 1
        else:
            e["rank"] = 1 + sum(1 for o in res if key(o) > key(e))
        e["sch"] = e["gpa"] >= THRESHOLD and not e["fail"]
    res.sort(key=lambda e: (e["rank"], e["sid"]))
    return [(e["sid"], e["name"], e["gpa"], e["rank"], e["sch"]) for e in res]


def _valid(d: dict) -> bool:
    truth = evaluate(d)
    by_role = {}
    for st in d["students"]:
        raw, fail = student_eval(st["rows"])
        if (raw * 100).denominator == 1:      # exact hundredth: float truncation would be fragile
            return False
        by_role[st["role"]] = (raw, math.floor(raw * 100), fail)
    for role in ("sch1", "sch2", "p595"):
        if by_role[role][1] < THRESHOLD:
            return False
    if by_role["p595"][2] or by_role["defer"][2]:
        return False
    a, b = by_role["tieA"], by_role["tieB"]
    if a[1] != b[1] or not any(v[1] < a[1] for v in by_role.values()):
        return False
    a, b = by_role["ntA"], by_role["ntB"]
    if a[1] != b[1] or a[0] == b[0] or not any(v[1] < a[1] for v in by_role.values()):
        return False
    if by_role["tieA"][1] == by_role["ntA"][1]:
        return False
    for f in VARIANTS:
        if evaluate(d, {f}) == truth:
            return False
    return True


_CACHE: dict[int, dict] = {}


def generate(seed: int) -> dict:
    if seed in _CACHE:
        return _CACHE[seed]
    for k in range(300):
        d = _attempt(seed, k)
        if d is not None and _valid(d):
            _CACHE[seed] = d
            return d
    raise RuntimeError(f"C09: no valid configuration for seed {seed}")


def truth(seed: int) -> list[dict]:
    return [{"sid": s, "name": n, "gpa": g, "rank": rk, "sch": sc} for s, n, g, rk, sc in evaluate(generate(seed))]


# ---------------------------------------------------------------- rendering

HEADER = ["学号", "姓名", "班级", "学年学期", "课程代码", "课程名称", "课程性质", "学分", "考核方式", "修读方式",
          "考试性质", "成绩", "备注"]


def render(workdir: Path, seed: int) -> None:
    d = generate(seed)
    fr = rng(seed, "fmt")
    rows: list[list] = [
        [C("南屿大学 教学班成绩一览表（2025-2026学年）", bold=True)],
        [f"开课学院：信息管理学院　　教学班：{CLASS}（含随班重修学生）　　导出：教务系统　　导出时间：2026-09-28 10:12"],
        [C(h, bold=True) for h in HEADER],
    ]
    merged = ["A1:M1", "A2:M2"]
    hidden: set[int] = set()
    for st in d["students"] + d["intruders"]:
        start = len(rows) + 1
        for i, x in enumerate(sorted(st["rows"], key=order_key)):
            s = x["score"]
            if isinstance(s, str):
                cell = s
            elif fr.random() < 0.12:
                cell = C(str(s), text=True, fmt="@")
            else:
                cell = s
            rows.append([C(st["sid"], text=True) if i == 0 else None, st["name"] if i == 0 else None,
                         st["cls"] if i == 0 else None, x["sem"], x["code"], x["cname"], x["nature"],
                         float(x["credit"]), x["assess"], x["mode"], x["exam"], cell, x["note"] or None])
            if x["hidden"]:
                hidden.add(len(rows))
        end = len(rows)
        if end > start:
            merged += [f"{col}{start}:{col}{end}" for col in "ABC"]
    widths = {"A": 13, "B": 9, "C": 20, "D": 13, "E": 10, "F": 20, "G": 10, "H": 6, "I": 9, "J": 9, "K": 9,
              "L": 8, "M": 32}
    write_xlsx(workdir / "成绩单.xlsx", [Sheet("成绩", rows, merged=merged, hidden_rows=hidden, col_widths=widths)])
    write(workdir / "绩点计算办法.md", RULES)
    write(workdir / "教务秘书留言.txt", SECRETARY)


RULES = """# 信息管理学院本科生学分绩点（GPA）计算办法

（学院教学办公室，2025 年 9 月修订。评奖评优、各类排名统一按本办法计算。）

## 一、计算范围

1. GPA 按学年计算。2025-2026 学年包括 2025-2026-1、2025-2026-2 两个学期；补考、缓考、重修的成绩都记在成绩单上对应的学期里。
2. 每门课程（以课程代码为准）只计一次学分、一个成绩，不论修读了几次。
3. 下列课程不计入 GPA（学分和绩点都不算）：
   - 免修课程。成绩单上免修课程“成绩”一栏显示的是认定分，只用于成绩单展示，不参加 GPA 计算；
   - 考核方式为“二级制”（通过 / 不通过，也就是 P/F）的课程。
4. 公共选修课（课程性质为“公共选修”）每学年计入 GPA 的不超过 4 学分。超过的，按绩点从高到低取，取满 4 学分为止，其余不计。目前公共选修课都是 2 学分。
   （注：2023 版办法里公选课不设上限，2025 版起改为上面的规定。）

## 二、成绩换算

1. 百分制成绩按下表换算绩点。成绩带小数的（如 89.5），先四舍五入取整（89.5 记 90），再查表；是否及格也按取整后的分数判断。

| 百分制成绩 | 绩点 |
|---|---|
| 90–100 | 4.0 |
| 85–89 | 3.7 |
| 82–84 | 3.3 |
| 78–81 | 3.0 |
| 75–77 | 2.7 |
| 72–74 | 2.3 |
| 68–71 | 2.0 |
| 64–67 | 1.5 |
| 60–63 | 1.0 |
| 60 以下 | 0 |

2. 五级制成绩先折算成百分制再查上表：优秀 95，良好 85，中等 75，及格 65，不及格 0。
3. 缺考按 0 分计。

## 三、补考、缓考、重修

1. 补考：补考及格的，该次成绩一律按 60 分计（绩点 1.0），不按补考卷面分；补考仍不及格的，按卷面分计（绩点为 0）。
2. 缓考：经批准缓考的，缓考考试的成绩按卷面分正常计，不按补考处理，不受 60 分的限制。缓考本身不算不及格。
3. 重修：同一门课程修读多次的（包括已经及格、申请重修提高成绩的），取各次中最高的一次；补考及格的那一次按 60 分参加比较。重修考得比原来低的，不影响原来的成绩。

## 四、GPA 计算

GPA = Σ（课程绩点 × 课程学分）÷ Σ 课程学分

结果保留两位小数，第三位及以后直接舍去，不四舍五入（例如 3.4567 记 3.45，2.999 记 2.99）。

## 五、排名

按保留两位小数以后的 GPA 从高到低排名。GPA 相同的名次并列，并列的占用名次：例如两人并列第 3 名，下一位是第 5 名。

## 六、学业奖学金申请资格

同时满足下面两条的，具备学业奖学金申请资格：

1. 本学年 GPA 不低于 3.30（按保留两位小数以后的数比较）；
2. 本学年没有任何不及格记录。只要本学年出现过一次不及格成绩就算，包括：初修不及格（后来补考或重修及格了也算）、补考不及格、重修不及格（包括已及格课程申请重修、重修成绩不及格的）、五级制“不及格”、二级制“不通过”、缺考。缓考、免修不算不及格。不计入 GPA 的课程（二级制课程、超出上限的公共选修课）也一样要看。
"""

SECRETARY = """陈老师（学院教学办） 2026-09-28 10:20

成绩表发给你们班了，说几点：

1. 这次是按教学班导出的，跟你们班一起上课的随班重修学生（外班的）也在表里。评奖只算你们本班同学，看“班级”那一列。
2. 有几位同学的成绩更正过（登分错了），更正后的那条记录备注里写了“成绩更正”。原来那条错误记录系统里删不掉，我在表里把那几行隐藏了，算的时候别把隐藏的旧记录算进去。
3. 缓考的同学，缓考考试是跟补考放在一起考的，系统里那条记录的“考试性质”显示成“补考”，其实是缓考，备注里写了“缓考”，请按缓考算，别当补考处理。原来那次考试的成绩栏显示的是“缓考”两个字。

有问题再找我。
"""
