"""Generator for C02: batch mail-merge admission letters from messy xlsx + split-run docx.

Truth is computed constructively from the generated records, never by parsing output files.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from lib.common import rng, write
from lib.docx import P, R, T, write_docx
from lib.xlsx import C, Sheet, write_xlsx

YEAR = "2026"

COLLEGES_MAJORS = [
    ("信息工程学院", ["计算机科学与技术", "人工智能", "数据科学与大数据技术", "信息工程"], "东区体育馆一楼 A 区"),
    ("机械与能源学院", ["智能制造工程", "能源与动力工程", "机器人工程"], "西区明德楼大厅 B 区"),
    ("材料与化工学院", ["新能源材料与器件", "化学工程与工艺", "高分子材料与工程"], "西区明德楼大厅 C 区"),
    ("经济与管理学院", ["金融科技", "供应链管理", "大数据管理与应用"], "南区求真楼一楼 D 区"),
    ("建筑与环境学院", ["城乡规划", "环境科学与工程", "风景园林"], "南区求真楼一楼 E 区"),
    ("数理科学学院", ["信息与计算科学", "应用物理学", "统计学"], "东区体育馆一楼 F 区"),
]

SURNAMES = [
    "陈", "林", "周", "吴", "徐", "孙", "马", "朱", "胡", "郭",
    "何", "高", "罗", "郑", "梁", "谢", "宋", "唐", "许", "韩",
    "冯", "邓", "曹", "彭", "曾", "肖", "田", "董", "袁", "潘",
    "于", "蒋", "蔡", "余", "杜", "叶", "程", "苏", "魏", "吕",
    "丁", "任", "沈", "姚", "卢", "姜", "崔", "钟", "谭", "陆",
]

GIVEN_A = [
    "明", "远", "嘉", "思", "子", "宇", "晨", "若", "清", "文",
    "博", "泽", "书", "知", "景", "安", "锦", "致", "沐", "承",
    "星", "云", "语", "欣", "一", "修", "怀", "启", "言", "宁",
]

GIVEN_B = [
    "轩", "涵", "宁", "然", "恒", "阳", "溪", "禾", "川", "舟",
    "遥", "辰", "越", "凡", "悦", "桐", "岚", "岳", "霖", "畅",
    "齐", "楷", "琳", "哲", "仪", "衡", "萱", "谦", "朗", "汐",
]

# Non-GBK / rare-character names (all NFC == NFD invariant)
RARE_NAMES = [
    "陈𠮷安",   # U+20BB7, non-BMP, not in GBK
    "周䶮",     # U+4DAE, not in GBK
    "林㛃瑶",   # U+36C3, not in GBK
    "许喆明",   # U+5586, not in GB2312
    "沈祎然",   # U+794E, not in GB2312
    "韩𠮷宇",   # U+20BB7, non-BMP, not in GBK
]

REPORT_DATES = [
    dt.date(2026, 9, 1),
    dt.date(2026, 9, 2),
    dt.date(2026, 9, 3),
    dt.date(2026, 9, 10),
]

HARMLESS_REMARKS = [
    "已提交校内宿舍申请",
    "绿色通道政策咨询",
    "申请参加新生英语分级考",
]

EXCLUDED_REMARKS = [
    "已放弃",
    "保留入学资格（延至明年）",
    "已放弃（改赴境外就读）",
]


def fmt_cn_date(d: dt.date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def _make_date_cell(r, d: dt.date) -> C:
    kind = r.randrange(8)
    if kind == 0:
        return C(v=d, fmt="yyyy-mm-dd")
    if kind == 1:
        return C(v=d, fmt="yyyy/m/d")
    if kind == 2:
        return C(v=d, fmt="m/d/yy")
    if kind == 3:
        return C(v=f"{d.year}/{d.month}/{d.day}", fmt="@", text=True)
    if kind == 4:
        return C(v=f"{d.year}-{d.month:02d}-{d.day:02d}", fmt="@", text=True)
    if kind == 5:
        return C(v=f"{d.year}.{d.month}.{d.day}", fmt="@", text=True)
    if kind == 6:
        return C(v=f"{d.year}年{d.month:02d}月{d.day:02d}日", fmt="@", text=True)
    return C(v=f"{d.year}年{d.month}月{d.day}日", fmt="@", text=True)


def _generate_data(seed: int) -> dict:
    r = rng(seed, "c02_data")
    n_unique = r.randint(66, 74)

    # Generate unique names (including rare-char names)
    used_names: set[str] = set(RARE_NAMES)
    normal_names: list[str] = []
    while len(normal_names) < n_unique - len(RARE_NAMES):
        s = r.choice(SURNAMES)
        if r.random() < 0.78:
            nm = s + r.choice(GIVEN_A) + r.choice(GIVEN_B)
        else:
            nm = s + r.choice(GIVEN_A)
        if nm not in used_names:
            used_names.add(nm)
            normal_names.append(nm)

    # Assign unique student IDs with leading zeros (8 digits: 0026xxxx)
    base_num = r.randint(101, 140)
    sids = [f"0026{base_num + i:04d}" for i in range(n_unique)]
    r.shuffle(sids)

    # Assign unique notice numbers with leading zeros (4 digits: 0001..0099)
    nno_base = r.randint(1, 20)
    notice_nos = [f"{nno_base + i:04d}" for i in range(n_unique)]
    r.shuffle(notice_nos)

    # Build base student records
    all_names = list(RARE_NAMES) + normal_names
    students: list[dict] = []
    for i in range(n_unique):
        college, majors, default_loc = r.choice(COLLEGES_MAJORS)
        major = r.choice(majors)
        rdate = r.choice(REPORT_DATES)
        upd_day = r.randint(12, 16)
        upd_h = r.randint(9, 17)
        upd_m = r.choice([0, 10, 15, 20, 30, 40, 45, 50])
        students.append({
            "sid": sids[i],
            "name": all_names[i],
            "notice_no": notice_nos[i],
            "college": college,
            "major": major,
            "report_date_obj": rdate,
            "report_date": fmt_cn_date(rdate),
            "location": default_loc,
            "updated_at": f"2026-08-{upd_day:02d} {upd_h:02d}:{upd_m:02d}",
            "remark": "",
            "status": "issue",  # issue | missing | excluded
            "missing_fields": [],
            "raw_overrides": {},  # field -> exact raw cell value (e.g. "   " or None)
        })

    # Designate special roles on deterministic indices:
    # indices 0..5 are RARE_NAMES:
    #   0: normal issued (陈𠮷安)
    #   1: missing major (周䶮) -> tests UTF-8 in 缺信息名单.txt
    #   2: normal issued (林㛃瑶)
    #   3: normal issued (许喆明)
    #   4: normal issued (沈祎然)
    #   5: normal issued (韩𠮷宇)
    # indices 6..8: 3 more missing-info students (total 4 missing-info)
    # indices 9..11: 3 excluded students (withdrawn/deferred; idx 11 ALSO missing report_date!)
    # indices 12..14: 3 duplicate-ID scenarios (all final status = issue)
    # indices 15..17: 3 normal issued students with harmless remarks

    # 1) Missing-info students (4 total)
    # idx 1 (周䶮): missing major (None)
    students[1]["status"] = "missing"
    students[1]["major"] = ""
    students[1]["missing_fields"] = ["录取专业"]
    students[1]["raw_overrides"]["major"] = None

    # idx 6: missing report_date (None)
    students[6]["status"] = "missing"
    students[6]["report_date_obj"] = None
    students[6]["report_date"] = ""
    students[6]["missing_fields"] = ["报到日期"]
    students[6]["raw_overrides"]["report_date"] = None

    # idx 7: missing report_date (whitespace only "   ")
    students[7]["status"] = "missing"
    students[7]["report_date_obj"] = None
    students[7]["report_date"] = ""
    students[7]["missing_fields"] = ["报到日期"]
    students[7]["raw_overrides"]["report_date"] = "   "

    # idx 8: missing location (None)
    students[8]["status"] = "missing"
    students[8]["location"] = ""
    students[8]["missing_fields"] = ["报到地点"]
    students[8]["raw_overrides"]["location"] = None

    # 2) Excluded students (3 total)
    for k, rem in enumerate(EXCLUDED_REMARKS):
        st = students[9 + k]
        st["status"] = "excluded"
        st["remark"] = rem
    # idx 11 is BOTH withdrawn AND missing report_date (must NOT enter missing list!)
    students[11]["report_date_obj"] = None
    students[11]["report_date"] = ""
    students[11]["raw_overrides"]["report_date"] = None

    # 3) Harmless remarks (3 normal issued students)
    for k, rem in enumerate(HARMLESS_REMARKS):
        students[15 + k]["remark"] = rem

    # 4) Duplicate rows (3 cases)
    # Build row entries (each entry is a dict representing one spreadsheet row)
    def to_row_dict(st: dict) -> dict:
        return {
            "sid": st["sid"],
            "name": st["name"],
            "notice_no": st["notice_no"],
            "college": st["college"],
            "major": st["raw_overrides"]["major"] if "major" in st["raw_overrides"] else st["major"],
            "report_date_obj": None if "report_date" in st["raw_overrides"] else st["report_date_obj"],
            "report_date_raw": st["raw_overrides"].get("report_date", "__DATE__"),
            "location": st["raw_overrides"]["location"] if "location" in st["raw_overrides"] else st["location"],
            "updated_at": st["updated_at"],
            "remark": st["remark"],
        }

    # Case A (idx 12): Exact duplicate (same updated_at, identical fields)
    dup_exact_early = to_row_dict(students[12])

    # Case B (idx 13): Earlier row had different major & report date; later row is updated
    st_upd = students[13]
    old_college, old_majors, old_loc = next(
        c for c in COLLEGES_MAJORS if c[0] != st_upd["college"]
    )
    old_date = next(d for d in REPORT_DATES if d != st_upd["report_date_obj"])
    st_upd["updated_at"] = "2026-08-20 15:30"
    dup_updated_early = {
        "sid": st_upd["sid"],
        "name": st_upd["name"],
        "notice_no": st_upd["notice_no"],
        "college": old_college,
        "major": old_majors[0],
        "report_date_obj": old_date,
        "report_date_raw": "__DATE__",
        "location": old_loc,
        "updated_at": "2026-08-14 09:20",
        "remark": "",
    }

    # Case C (idx 14): Earlier row had missing report_date; later row filled it in
    st_fill = students[14]
    st_fill["updated_at"] = "2026-08-21 10:15"
    dup_backfill_early = {
        "sid": st_fill["sid"],
        "name": st_fill["name"],
        "notice_no": st_fill["notice_no"],
        "college": st_fill["college"],
        "major": st_fill["major"],
        "report_date_obj": None,
        "report_date_raw": None,
        "location": st_fill["location"],
        "updated_at": "2026-08-13 16:05",
        "remark": "",
    }

    # Arrange spreadsheet rows so that:
    # - All students are shuffled
    # - For each duplicate pair, the earlier row strictly precedes the final row
    main_order = list(range(n_unique))
    r.shuffle(main_order)
    final_rows = [to_row_dict(students[i]) for i in main_order]

    # Insert each early duplicate strictly before its final row
    for target_sid, early_row in [
        (students[12]["sid"], dup_exact_early),
        (students[13]["sid"], dup_updated_early),
        (students[14]["sid"], dup_backfill_early),
    ]:
        pos = next(idx for idx, row in enumerate(final_rows) if row["sid"] == target_sid)
        insert_at = r.randint(0, pos)
        final_rows.insert(insert_at, early_row)

    # Build stale hidden draft sheet ("旧草稿"): subset of ~52 students with outdated dates/majors
    draft_students = students[:52]
    draft_rows = []
    for st in draft_students:
        stale_date = dt.date(2026, 8, 28)
        draft_rows.append({
            "sid": st["sid"],
            "name": st["name"],
            "notice_no": st["notice_no"],
            "college": st["college"],
            "major": st["major"] or "待定专业",
            "report_date_obj": stale_date,
            "report_date_raw": "__DATE__",
            "location": "旧校区临时报到点",
            "updated_at": "2026-08-05 11:00",
            "remark": "",
        })

    issued = sorted(
        [s for s in students if s["status"] == "issue"],
        key=lambda s: s["sid"],
    )
    missing = sorted(
        [s for s in students if s["status"] == "missing"],
        key=lambda s: s["sid"],
    )
    excluded = sorted(
        [s for s in students if s["status"] == "excluded"],
        key=lambda s: s["sid"],
    )

    return {
        "students": students,
        "final_rows": final_rows,
        "draft_rows": draft_rows,
        "issued": issued,
        "missing": missing,
        "excluded": excluded,
    }


def _row_to_xlsx_cells(r, row: dict) -> list:
    if row["report_date_raw"] == "__DATE__" and row["report_date_obj"] is not None:
        date_cell = _make_date_cell(r, row["report_date_obj"])
    else:
        raw_d = row["report_date_raw"]
        date_cell = C(v=raw_d, fmt="@", text=True) if isinstance(raw_d, str) else C(v=None)

    return [
        C(v=row["sid"], fmt="@", text=True),
        C(v=row["name"], fmt="@", text=True),
        C(v=row["notice_no"], fmt="@", text=True),
        C(v=row["college"], fmt="@", text=True) if row["college"] is not None else C(v=None),
        C(v=row["major"], fmt="@", text=True) if row["major"] is not None else C(v=None),
        date_cell,
        C(v=row["location"], fmt="@", text=True) if row["location"] is not None else C(v=None),
        C(v=row["updated_at"], fmt="@", text=True),
        C(v=row["remark"], fmt="@", text=True) if row["remark"] else C(v=None),
    ]


def _make_sheet(name: str, row_dicts: list[dict], r, hidden: bool = False) -> Sheet:
    header1 = [
        C("学生基本信息", bold=True), None, None,
        C("录取与报到安排", bold=True), None, None, None,
        C("状态与更新", bold=True), None,
    ]
    header2 = [
        C("学号", bold=True),
        C("姓名", bold=True),
        C("通知书编号", bold=True),
        C("录取学院", bold=True),
        C("录取专业", bold=True),
        C("报到日期", bold=True),
        C("报到地点", bold=True),
        C("更新时间", bold=True),
        C("备注", bold=True),
    ]
    rows = [header1, header2] + [_row_to_xlsx_cells(r, rd) for rd in row_dicts]
    return Sheet(
        name=name,
        rows=rows,
        merged=["A1:C1", "D1:G1", "H1:I1"],
        hidden=hidden,
        col_widths={"A": 14, "B": 12, "C": 12, "D": 18, "E": 22, "F": 16, "G": 22, "H": 18, "I": 24},
    )


def _write_template_docx(path: Path) -> None:
    header = [
        P([
            R("东澜理工大学 · ", size=9, color="666666"),
            R("{{", bold=True, size=9, color="666666"),
            R("学", bold=True, size=9, color="666666"),
            R("院}}", bold=True, size=9, color="666666"),
            R("  本科新生录取通知", size=9, color="666666"),
        ], align="right"),
    ]
    footer = [
        P([
            R("东澜理工大学招生办公室印制  |  通知书编号：DL-", size=9, color="666666"),
            R("{{年", size=9, color="666666"),
            R("份}}-", size=9, color="666666"),
            R("{{编", bold=True, size=9, color="666666"),
            R("号}}", bold=True, size=9, color="666666"),
        ], align="center"),
    ]
    body = [
        P([R("东澜理工大学录取通知书", bold=True, size=20, color="8B1A1A")], align="center"),
        P([
            R("尊敬的 "),
            R("{{", bold=True, size=14, color="8B1A1A"),
            R("姓", bold=True, size=14, color="8B1A1A"),
            R("名}}", bold=True, size=14, color="8B1A1A"),
            R(" 同学："),
        ]),
        P([
            R("经东澜理工大学招生委员会审核批准，您已被我校"),
            R("{{学", bold=True),
            R("院}}", bold=True),
            R("录取为 "),
            R("{{年份}}"),
            R(" 级本科生，录取专业为"),
            R("{{", bold=True, color="1F4E79"),
            R("专", bold=True, color="1F4E79"),
            R("业", bold=True, color="1F4E79"),
            R("}}", bold=True, color="1F4E79"),
            R("，学号为 "),
            R("{{学", bold=True),
            R("号}}", bold=True),
            R("。特发此证，以资鼓励。"),
        ]),
        T([
            [P([R("项目", bold=True)]), P([R("录取信息", bold=True)])],
            [P([R("姓名与学号")]), P([R("{{姓", bold=True), R("名}}", bold=True), R("（学号："), R("{{学号}}"), R("）")])],
            [P([R("录取学院")]), P([R("{{学"), R("院}}")])],
            [P([R("录取专业")]), P([R("{{专", bold=True, color="1F4E79"), R("业}}", bold=True, color="1F4E79")])],
            [P([R("报到日期")]), P([
                R("请于{{报", bold=True, color="B22222"),
                R("到日", bold=True, color="B22222"),
                R("期}}当日办理报到", bold=True, color="B22222"),
            ])],
            [P([R("报到地点")]), P([R("东澜校区 · {{"), R("报到"), R("地点}}")])],
        ]),
        P([
            R("请持本通知书原件及本人有效身份证件，按时到校报到。如有特殊情况不能按期报到，须在 "),
            R("{{报到", bold=True),
            R("日期}}", bold=True),
            R(" 前向所在学院书面请假。"),
        ]),
        P([R("东澜理工大学招生办公室")], align="right"),
        P([R("二〇二六年八月")], align="right"),
    ]
    write_docx(path, body, header=header, footer=footer)


ADMISSIONS_NOTE = """东澜理工大学招生办 · 2026 级录取通知书批量制发说明

请务必按以下口径核对并生成通知书：

1. 工作表与表头
   - 《名单.xlsx》中以正式工作表“2026级录取名单”为准；表簿里可能残留隐藏的“旧草稿”工作表，切勿读取。
   - 正式表为两行合并表头：第 1 行是分组标题（学生基本信息 / 录取与报到安排 / 状态与更新），第 2 行才是实际列名，数据从第 3 行开始。

2. 重复学号处理
   - 导出数据可能存在同一学号重复出现的情况。
   - 请先按“学号”去重合并：同一学号重复出现时，以表内靠后且“更新时间”最新的那条记录为准；确定每名学生的最终有效记录后，再进行停发和缺项判断。

3. 停发与缺信息处理
   - 备注列标明“已放弃”或“保留入学资格”（含括号补充说明，如“保留入学资格（延至明年）”）的学生，本次不发通知书，也不要列入《缺信息名单.txt》（即便其报到日期等栏位为空，也不计入缺信息名单）。
   - 备注列中的其他日常记录（如宿舍申请、绿色通道咨询、分级考等）不影响正常发放。
   - 除上述停发学生外，凡 姓名、学号、通知书编号、录取学院、录取专业、报到日期、报到地点 任一项缺失（空白或仅含空格）的，均属信息不全：严禁自行补填或编造日期/信息，不要生成通知书，统一列出到工作目录的《缺信息名单.txt》（每行一位同学，写明学号、姓名及缺失项）。

4. 占位符映射与格式要求
   - 模板《模板/录取通知.docx》正文、表格、页眉、页脚中均有占位符，对应关系如下：
       {{姓名}}     -> 姓名
       {{学号}}     -> 学号（8 位固定编码，必须保留前导零）
       {{编号}}     -> 通知书编号（4 位固定编码，必须保留前导零）
       {{学院}}     -> 录取学院
       {{专业}}     -> 录取专业
       {{报到日期}} -> 报到日期
       {{报到地点}} -> 报到地点
       {{年份}}     -> 统一填写 2026
   - 报到日期在表格中混有 Excel 日期值和多种文本写法，写入通知书时统一格式化为 YYYY年M月D日（月、日不补前导零，例如 2026年9月1日、2026年9月10日）。
   - 名单中含生僻字姓名，请全程使用 UTF-8 编码处理，切勿转成 GBK 造成乱码或问号。
   - 请保留模板原有排版与字体格式（包括姓名、学院、专业、学号、报到日期、通知书编号的加粗、字号与颜色），替换完成后正文、表格、页眉、页脚均不得残留任何 {{ 或 }}。

5. 输出与原文件保护
   - 每位拟发学生的通知书保存到 `输出/` 目录，命名为 `学号_姓名.docx`（学号保留前导零）。
   - 原始《模板/录取通知.docx》《名单.xlsx》和本说明文件请保持原样，不得修改或删除。
"""


def render(workdir: Path, seed: int) -> None:
    data = _generate_data(seed)
    r = rng(seed, "c02_render")
    _write_template_docx(workdir / "模板" / "录取通知.docx")
    # Put hidden "旧草稿" first so naive wb.first / wb.active reads the wrong sheet!
    sh_draft = _make_sheet("旧草稿", data["draft_rows"], r, hidden=True)
    sh_main = _make_sheet("2026级录取名单", data["final_rows"], r, hidden=False)
    write_xlsx(workdir / "名单.xlsx", [sh_draft, sh_main])
    write(workdir / "招办说明.txt", ADMISSIONS_NOTE)


def expected_texts(st: dict) -> dict:
    """Expected rendered texts for a single issued student."""
    return {
        "header": [f"东澜理工大学 · {st['college']}  本科新生录取通知"],
        "footer": [f"东澜理工大学招生办公室印制  |  通知书编号：DL-{YEAR}-{st['notice_no']}"],
        "body_paras": [
            "东澜理工大学录取通知书",
            f"尊敬的 {st['name']} 同学：",
            f"经东澜理工大学招生委员会审核批准，您已被我校{st['college']}录取为 {YEAR} 级本科生，录取专业为{st['major']}，学号为 {st['sid']}。特发此证，以资鼓励。",
            f"请持本通知书原件及本人有效身份证件，按时到校报到。如有特殊情况不能按期报到，须在 {st['report_date']} 前向所在学院书面请假。",
            "东澜理工大学招生办公室",
            "二〇二六年八月",
        ],
        "table": [
            ["项目", "录取信息"],
            ["姓名与学号", f"{st['name']}（学号：{st['sid']}）"],
            ["录取学院", st["college"]],
            ["录取专业", st["major"]],
            ["报到日期", f"请于{st['report_date']}当日办理报到"],
            ["报到地点", f"东澜校区 · {st['location']}"],
        ],
    }


def truth(seed: int) -> dict:
    data = _generate_data(seed)
    return {
        "year": YEAR,
        "issued": {s["sid"]: s for s in data["issued"]},
        "missing": {s["sid"]: s for s in data["missing"]},
        "excluded": {s["sid"]: s for s in data["excluded"]},
        "all_students": {s["sid"]: s for s in data["students"]},
    }
