"""Generator for S07: batch extract mainland China mobile numbers and emails."""
from __future__ import annotations

from pathlib import Path

from lib.common import rng, write

PREFIXES = [
    "130", "131", "133", "135", "136", "138", "139",
    "150", "151", "152", "156", "158", "159",
    "176", "177", "180", "182", "185", "186", "188", "189",
    "198", "199",
]

NAMES = [
    ("周明轩", "zhou.mingxuan"),
    ("林雨桐", "lin.yutong"),
    ("陈志远", "chen.zhiyuan"),
    ("许嘉宁", "xu.jianing"),
    ("沈清河", "shen.qinghe"),
    ("陆思远", "lu.siyuan"),
    ("顾安然", "gu.anran"),
    ("宋知行", "song.zhixing"),
    ("程景明", "cheng.jingming"),
    ("何书瑶", "he.shuyao"),
    ("梁承泽", "liang.chengze"),
    ("谢婉清", "xie.wanqing"),
    ("彭宇航", "peng.yuhang"),
    ("董明月", "dong.mingyue"),
    ("曹景行", "cao.jingxing"),
    ("袁知微", "yuan.zhiwei"),
    ("傅云深", "fu.yunshen"),
    ("姜若琳", "jiang.ruolin"),
    ("汪子墨", "wang.zimo"),
    ("潘若水", "pan.ruoshui"),
    ("韩叙白", "han.xubai"),
    ("邱明朗", "qiu.minglang"),
    ("方知夏", "fang.zhixia"),
    ("唐念安", "tang.nianan"),
    ("苏景澜", "su.jinglan"),
    ("叶星辰", "ye.xingchen"),
]

DOMAINS = [
    "xinghe-tech.cn",
    "qingyun-data.com",
    "nanfeng.example.com",
    "beichen-lab.cn",
    "haichao-group.net",
    "linxi-studio.cn",
    "songhe-ops.com",
]

FILE_TITLES = [
    "客户邮件_华东区.txt",
    "客户邮件_华南区.txt",
    "会议签到_产品评审.txt",
    "会议签到_渠道对接.txt",
    "微信群记录_项目组.txt",
    "微信群记录_售后支持.txt",
    "展会名片整理_01.txt",
    "展会名片整理_02.txt",
    "供应商联络单.txt",
    "合作方通讯录摘录.txt",
    "活动报名回执.txt",
    "采购跟进备忘.txt",
]

COMPANIES = [
    "星河智造科技",
    "青云数据服务",
    "南风供应链",
    "北辰软件实验室",
    "海潮工业设备",
    "林溪创意工作室",
    "松禾物流科技",
]

ROLES = ["产品经理", "商务对接", "采购负责人", "技术顾问", "项目统筹", "市场总监", "售后主管"]


def _fmt_phone(num: str, hyphen: bool) -> str:
    if not hyphen:
        return num
    return f"{num[:3]}-{num[3:7]}-{num[7:]}"


def _mixed_case_email(email: str, r) -> str:
    local, dom = email.split("@", 1)
    parts_l = [p.capitalize() for p in local.split(".")]
    parts_d = [p.upper() if i == len(dom.split(".")) - 1 else p.capitalize() for i, p in enumerate(dom.split("."))]
    if r.random() < 0.5:
        return ".".join(parts_l) + "@" + ".".join(parts_d)
    return local.upper() + "@" + dom.capitalize()


def _build_data(seed: int) -> tuple[dict[str, str], list[str], list[str]]:
    r = rng(seed, "s07_data")
    n_files = r.randint(8, 12)
    n_phones = r.randint(17, 23)
    n_emails = r.randint(16, 21)

    # Generate unique 11-digit mobile numbers
    phones_set: set[str] = set()
    while len(phones_set) < n_phones:
        p = r.choice(PREFIXES) + "".join(str(r.randint(0, 9)) for _ in range(8))
        phones_set.add(p)
    phones = sorted(phones_set)
    r.shuffle(phones)

    # Partition phones: some hyphen-only, some mixed (plain+hyphen), rest plain
    n_hyphen_only = 4
    n_mixed = 3
    hyphen_only = set(phones[:n_hyphen_only])
    mixed_phones = set(phones[n_hyphen_only : n_hyphen_only + n_mixed])

    # Generate unique emails (canonical lowercase)
    people = list(NAMES)
    r.shuffle(people)
    emails: list[str] = []
    seen_e: set[str] = set()
    role_prefixes = ["sales", "support", "bd", "hr", "finance", "ops", "contact"]
    idx = 0
    while len(emails) < n_emails:
        if idx < len(people):
            local = people[idx][1]
            if r.random() < 0.25:
                local = f"{local}{r.randint(10, 99)}"
        else:
            local = f"{r.choice(role_prefixes)}_{r.choice(['east', 'south', 'north', 'vip', 'team'])}"
        dom = r.choice(DOMAINS)
        em = f"{local}@{dom}".lower()
        idx += 1
        if em not in seen_e:
            seen_e.add(em)
            emails.append(em)

    upper_only_emails = set(emails[:5])
    mixed_case_emails = set(emails[5:9])

    # Build occurrence entries so every phone & email appears at least once, plus duplicates
    phone_mentions: list[tuple[str, bool]] = []
    for p in phones:
        if p in hyphen_only:
            phone_mentions.append((p, True))
            if r.random() < 0.4:
                phone_mentions.append((p, True))
        elif p in mixed_phones:
            phone_mentions.append((p, False))
            phone_mentions.append((p, True))
        else:
            phone_mentions.append((p, False))
            if r.random() < 0.45:
                phone_mentions.append((p, False))
    r.shuffle(phone_mentions)

    email_mentions: list[tuple[str, str]] = []
    for em in emails:
        if em in upper_only_emails:
            email_mentions.append((em, _mixed_case_email(em, r)))
        elif em in mixed_case_emails:
            email_mentions.append((em, em))
            email_mentions.append((em, _mixed_case_email(em, r)))
        else:
            email_mentions.append((em, em))
            if r.random() < 0.4:
                email_mentions.append((em, em))
    r.shuffle(email_mentions)

    # Decoy long numbers (> 11 digits containing 1[3-9]\d{9} substring)
    decoys = [
        ("订单编号", f"{r.choice(PREFIXES)}2026{r.randint(10000000, 99999999)}"),
        ("快递单号", f"SF{r.choice(PREFIXES)}{r.randint(10000000000, 99999999999)}"),
        ("运单编号", f"{r.choice(PREFIXES)}{r.randint(100000000000, 999999999999)}"),
        ("流水参考号", f"622202{r.choice(PREFIXES)}{r.randint(100000000, 999999999)}"),
        ("批次编码", f"2026{r.choice(PREFIXES)}{r.randint(100000000, 999999999)}"),
        ("回执单号", f"JD{r.choice(PREFIXES)}{r.randint(1000000000, 9999999999)}"),
    ]

    # Distribute mentions into n_files documents
    chosen_files = FILE_TITLES[:n_files]
    buckets_p: list[list[tuple[str, bool]]] = [[] for _ in range(n_files)]
    buckets_e: list[list[tuple[str, str]]] = [[] for _ in range(n_files)]
    for i, pm in enumerate(phone_mentions):
        buckets_p[i % n_files].append(pm)
    for i, em in enumerate(email_mentions):
        buckets_e[(i * 3 + 1) % n_files].append(em)

    files: dict[str, str] = {}
    for fi, fname in enumerate(chosen_files):
        lines: list[str] = []
        p_list = buckets_p[fi]
        e_list = buckets_e[fi]
        n_items = max(len(p_list), len(e_list))

        if "邮件" in fname:
            sender_name = r.choice(NAMES)[0]
            lines.append(f"主题：关于二季度项目对接与联系人确认（{r.choice(COMPANIES)}）")
            lines.append(f"发件人：{sender_name}")
            lines.append(f"日期：2026-04-{r.randint(1, 28):02d} {r.randint(9, 18):02d}:{r.randint(10, 55):02d}")
            lines.append("")
            lines.append("您好，以下是本次对接的几位同事联系方式，方便后续同步进度：")
            for k in range(n_items):
                cname = r.choice(NAMES)[0]
                role = r.choice(ROLES)
                parts = [f"- {cname}（{role}）"]
                if k < len(p_list):
                    parts.append(f"手机：{_fmt_phone(p_list[k][0], p_list[k][1])}")
                if k < len(e_list):
                    parts.append(f"邮箱：<{e_list[k][1]}>")
                lines.append("，".join(parts) + "。")
            if fi < len(decoys):
                label, val = decoys[fi]
                lines.append(f"另附上次寄送样品的{label}：{val}，座机 021-6{r.randint(1000000, 9999999)} 也可查件。")
        elif "签到" in fname:
            lines.append(f"【会议签到表】日期：2026-05-{r.randint(1, 25):02d}")
            lines.append("序号 | 姓名 | 公司 | 电话 | 邮箱")
            for k in range(n_items):
                cname = r.choice(NAMES)[0]
                comp = r.choice(COMPANIES)
                ph = _fmt_phone(p_list[k][0], p_list[k][1]) if k < len(p_list) else "暂未填写"
                em = e_list[k][1] if k < len(e_list) else "暂未填写"
                lines.append(f"{k + 1} | {cname} | {comp} | {ph} | {em}")
            if fi < len(decoys):
                label, val = decoys[fi]
                lines.append(f"备注：会议物料{label}为 {val}，会议室分机 010-8{r.randint(1000000, 9999999)}。")
        elif "群记录" in fname:
            lines.append(f"=== {fname.replace('.txt', '')} 导出片段 ===")
            for k in range(n_items):
                cname = r.choice(NAMES)[0]
                hh = r.randint(9, 21)
                mm = r.randint(0, 59)
                msg_parts = []
                if k < len(p_list):
                    msg_parts.append(f"电话打 {_fmt_phone(p_list[k][0], p_list[k][1])} 就行")
                if k < len(e_list):
                    msg_parts.append(f"资料发 {e_list[k][1]} 抄送一下")
                lines.append(f"[{hh:02d}:{mm:02d}] {cname}：{'，'.join(msg_parts)}。")
            if fi < len(decoys):
                label, val = decoys[fi]
                lines.append(f"[19:20] 助理小吴：刚查了下{label}是 {val} ，签收后会同步。")
        else:
            lines.append(f"整理清单：{fname.replace('.txt', '')}")
            lines.append("----------------------------------------")
            for k in range(n_items):
                cname = r.choice(NAMES)[0]
                comp = r.choice(COMPANIES)
                lines.append(f"联系人：{cname}（{comp} / {r.choice(ROLES)}）")
                if k < len(p_list):
                    lines.append(f"  手机：{_fmt_phone(p_list[k][0], p_list[k][1])}")
                if k < len(e_list):
                    lines.append(f"  Email: {e_list[k][1]}")
                lines.append("")
            if fi < len(decoys):
                label, val = decoys[fi]
                lines.append(f"附件单据{label}：{val}（仅财务归档用）")

        files[fname] = "\n".join(lines) + "\n"

    return files, sorted(phones), sorted(emails)


def render(workdir: Path, seed: int) -> None:
    files, _, _ = _build_data(seed)
    for fname, content in sorted(files.items()):
        write(workdir / "名片和邮件" / fname, content)


def truth(seed: int) -> dict:
    _, phones, emails = _build_data(seed)
    return {
        "phones": phones,
        "emails": emails,
    }
