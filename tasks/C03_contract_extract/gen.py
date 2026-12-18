"""Generator for C03: contract & supplemental agreement extraction into a clean Excel ledger.

Truth is computed constructively from generated contract and supplement events, never by parsing output files.
"""
from __future__ import annotations

import calendar
import datetime as dt
from pathlib import Path

from lib.common import rng, write
from lib.docx import P, R, T, write_docx

OUR_COMPANY = "星海智联科技有限公司"

DIGITS_CN = "零壹贰叁肆伍陆柒捌玖"

COMPANIES = [
    "澄明数科有限公司",
    "云帆智运物流有限公司",
    "青禾工业自动化股份有限公司",
    "沧澜云算科技有限公司",
    "启衡建筑装饰工程有限公司",
    "朗曜精密仪器有限公司",
    "森屿环境监测技术有限公司",
    "磐石企业管理咨询有限公司",
    "远景新材料科技有限公司",
    "瑞川供应链管理有限公司",
    "沐风数字传媒有限公司",
    "博远机电设备有限公司",
    "清源节能环保科技有限公司",
    "安辰信息安全技术有限公司",
    "弘毅检验检测有限公司",
    "嘉木办公家具制造有限公司",
    "星河数据存储有限公司",
    "锦途差旅服务有限公司",
    "景行软件工程有限公司",
    "恒润物业服务有限公司",
    "天枢通信网络科技有限公司",
    "思源医疗器械科技有限公司",
    "万象会展策划有限公司",
    "东旭新能源科技有限公司",
    "华清光电技术有限公司",
    "辰光生物医药研发有限公司",
    "知行人力资源服务有限公司",
    "领航工业设计有限公司",
    "蓝海跨境商贸有限公司",
    "明德知识产权代理有限公司",
]

CONTRACT_TITLES = [
    "技术开发与运维服务合同",
    "软硬件设备采购合同",
    "企业云资源租赁服务协议",
    "物流仓储与配送服务合同",
    "办公空间装修与维保协议",
    "信息安全等级保护咨询合同",
    "年度检测与认证服务协议",
    "数据平台集成建设合同",
    "精密仪表定制采购合同",
    "系统软件许可及维保合同",
]

_TO_FULLWIDTH = str.maketrans("0123456789.,-:", "０１２３４５６７８９．，－：")


def cents_to_cn_upper(cents: int, *, use_yuan_alt: bool = False, use_zheng_alt: bool = False) -> str:
    """Convert non-negative amount in fen (cents) to standard PRC financial uppercase RMB."""
    assert cents >= 0
    yuan, rem = divmod(cents, 100)
    jiao, fen = divmod(rem, 10)

    def sec(n: int) -> str:
        q, r = divmod(n, 1000)
        b, r = divmod(r, 100)
        s, g = divmod(r, 10)
        out = []
        need_zero = False
        for d, u in ((q, "仟"), (b, "佰"), (s, "拾"), (g, "")):
            if d == 0:
                if out:
                    need_zero = True
            else:
                if need_zero:
                    out.append("零")
                    need_zero = False
                out.append(DIGITS_CN[d] + u)
        return "".join(out)

    yi = yuan // 100_000_000
    wan = (yuan % 100_000_000) // 10_000
    ge = yuan % 10_000
    parts: list[str] = []
    if yi > 0:
        parts.append(sec(yi) + "亿")
    if wan > 0:
        if yi > 0 and wan < 1000:
            parts.append("零")
        parts.append(sec(wan) + "万")
    if ge > 0:
        if (yi > 0 or wan > 0) and (wan == 0 or ge < 1000):
            parts.append("零")
        parts.append(sec(ge))
    if yuan == 0:
        parts.append("零")

    yuan_ch = "圆" if use_yuan_alt else "元"
    zheng_ch = "正" if use_zheng_alt else "整"
    if jiao == 0 and fen == 0:
        dec = zheng_ch
    elif jiao > 0 and fen == 0:
        dec = f"{DIGITS_CN[jiao]}角{zheng_ch}"
    elif jiao == 0 and fen > 0:
        dec = f"零{DIGITS_CN[fen]}分"
    else:
        dec = f"{DIGITS_CN[jiao]}角{DIGITS_CN[fen]}分"
    return "人民币" + "".join(parts) + yuan_ch + dec


def add_term(start: dt.date, *, years: int = 0, months: int = 0, minus_one: bool = True) -> dt.date:
    total_m = (start.year + years) * 12 + (start.month - 1) + months
    ty, tm0 = divmod(total_m, 12)
    tm = tm0 + 1
    last_day = calendar.monthrange(ty, tm)[1]
    target = dt.date(ty, tm, min(start.day, last_day))
    return target - dt.timedelta(days=1) if minus_one else target


def fmt_date_cn(d: dt.date, *, pad: bool = False, fullwidth: bool = False) -> str:
    if pad:
        s = f"{d.year}年{d.month:02d}月{d.day:02d}日"
    else:
        s = f"{d.year}年{d.month}月{d.day}日"
    return s.translate(_TO_FULLWIDTH) if fullwidth else s


def fmt_money_lower(cents: int, *, fullwidth: bool = False) -> str:
    s = f"{cents / 100:,.2f}"
    if fullwidth:
        return "￥" + s.translate(_TO_FULLWIDTH)
    return "¥" + s


def _messy_id(canon_id: str, style: int) -> str:
    # canon_id is HT-YYYY-NNN
    _, yyyy, nnn = canon_id.split("-")
    n_int = int(nnn)
    if style == 0:
        return f"HT{yyyy}{nnn}"
    if style == 1:
        return f"ht-{yyyy}-{n_int}"
    if style == 2:
        return f"HT {yyyy}-{nnn}"
    if style == 3:
        return f"HT—{yyyy}—{nnn}"
    if style == 4:
        return f"HT－{yyyy}－{n_int:02d}" if n_int < 100 else f"HT－{yyyy}－{nnn}"
    if style == 5:
        return f"ht {yyyy} {n_int}"
    return canon_id


def _generate_data(seed: int) -> dict:
    r = rng(seed, "c03_data")
    companies = list(COMPANIES)
    r.shuffle(companies)

    # 28 contracts: 1 from 2024, 5 from 2025, 22 from 2026
    n_2025 = 5
    n_2026 = 22
    seq_2024 = r.randint(1, 9)
    seqs_2025 = sorted(r.sample(range(1, 35), n_2025))
    seqs_2026 = sorted(r.sample(range(1, 45), n_2026))
    canon_ids = (
        [f"HT-2024-{seq_2024:03d}"]
        + [f"HT-2025-{s:03d}" for s in seqs_2025]
        + [f"HT-2026-{s:03d}" for s in seqs_2026]
    )
    assert len(canon_ids) == 28

    # Build 28 contracts
    # Assign deterministic special roles across indices:
    #   0: 2024 leap-day start (2024-02-29, 3 years -> 2027-02-27), docx
    #   1: 2025 month-end start (2025-10-31, 16 months -> 2027-02-27), txt (OCR)
    #   2: 2025 contract modified by Supplement 6 (both amount + term revision), docx
    #   3..5: other 2025 contracts
    #   6: 2026 large 亿-scale contract (e.g. 103,500,000.00), docx
    #   7: 2026 double-supplement target (c_double), docx
    #   8: 2026 Supplement 3 target (amount change with upper/lower mismatch inside supplement!), txt
    #   9: 2026 Supplement 4 target (explicit expiry date change), docx
    #  10: 2026 Supplement 5 target (our company is Party B + counterparty renamed!), txt
    #  11: 2026 Terminated contract (c_term), docx
    #  12..15: 4 original contracts with uppercase vs lowercase amount discrepancies!
    #  16: 2026 31st-to-30-day-month clamp (2026-03-31, 18 months -> 2027-09-29), txt
    #  17: 2026 leap-year crossing (2026-05-10, 2 years -> 2028-05-09), docx
    #  18..27: regular contracts (mix of explicit end date, N years, M months; mix of docx/txt; some with our company as Party B)

    # Indices where our company is Party B (6 contracts total, including idx 10 which gets renamed!)
    party_b_indices = {3, 10, 14, 19, 22, 26}

    # Build varied realistic amounts (in cents)
    def rand_cents() -> int:
        base = r.randint(45, 4800) * 1000  # 45,000 .. 4,800,000 yuan
        extra = r.choice([0, 0, 0, 50, 80, 120, 350, 650]) * 100
        dec = r.choice([0, 0, 0, 0, 40, 50, 85, 5, 25])
        return base * 100 + extra + dec

    contracts: list[dict] = []
    for i, cid in enumerate(canon_ids):
        year = int(cid.split("-")[1])
        is_txt = (i in {1, 4, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 27})
        our_role = "B" if i in party_b_indices else "A"
        cp = companies[i]
        title = r.choice(CONTRACT_TITLES)

        # Determine amount (true_cents vs displayed lowercase_cents)
        use_yuan_alt = (i in {5, 19})
        use_zheng_alt = (i in {15, 23})
        if i == 6:
            # 亿-scale contract
            true_cents = (100_000_000 + r.randint(2, 9) * 1_000_000 + r.choice([500_000, 350_000, 80_000])) * 100
            lower_cents = true_cents
        elif i == 12:
            # Discrepancy 1: off by 10x in lowercase (e.g. 1,085,000.00 vs 108,500.00)
            true_cents = (1_000_000 + r.randint(2, 9) * 10_000 + r.randint(1, 9) * 1_000) * 100
            lower_cents = true_cents // 10
        elif i == 13:
            # Discrepancy 2: zero-crossing digit transposition (e.g. 300,650.85 vs 306,500.85)
            d_wan = r.randint(2, 8)
            d_bai = r.randint(3, 8)
            d_shi = r.randint(2, 7)
            true_cents = (d_wan * 100_000 + d_bai * 100 + d_shi * 10) * 100 + 85
            lower_cents = (d_wan * 100_000 + d_bai * 1000 + d_shi * 100) * 100 + 85
        elif i == 14:
            # Discrepancy 3: 零X分 vs .X0 (e.g. 420,000.05 vs 420,000.50)
            k_wan = r.randint(25, 65)
            fen = r.randint(3, 9)
            true_cents = k_wan * 10_000 * 100 + fen
            lower_cents = k_wan * 10_000 * 100 + fen * 10
        elif i == 15:
            # Discrepancy 4: X角正 vs .0X (e.g. 158,300.40 vs 158,300.04)
            k = r.randint(120, 290) * 1000 + r.randint(1, 9) * 100
            jiao = r.randint(2, 8)
            true_cents = k * 100 + jiao * 10
            lower_cents = k * 100 + jiao
            use_zheng_alt = True
        else:
            true_cents = rand_cents()
            lower_cents = true_cents

        # Determine dates & term style
        if i == 0:
            start = dt.date(2024, 2, 29)
            term_kind = "years"
            term_val = 3
            expiry = add_term(start, years=3)
            sign_date = dt.date(2024, 2, 26)
        elif i == 1:
            start = dt.date(2025, 10, 31)
            term_kind = "months"
            term_val = 16
            expiry = add_term(start, months=16)
            sign_date = dt.date(2025, 10, 28)
        elif i == 2:
            # Modified by Supplement 6 (term changes from 12 months to 24 months)
            start = dt.date(2025, r.randint(5, 8), r.choice([1, 10, 15, 20]))
            term_kind = "months"
            term_val = 12
            expiry = add_term(start, months=12)
            sign_date = start - dt.timedelta(days=3)
        elif i == 16:
            start = dt.date(2026, 3, 31)
            term_kind = "months"
            term_val = 18
            expiry = add_term(start, months=18)
            sign_date = dt.date(2026, 3, 27)
        elif i == 17:
            start = dt.date(2026, 5, 10)
            term_kind = "years"
            term_val = 2
            expiry = add_term(start, years=2)
            sign_date = dt.date(2026, 5, 6)
        else:
            m = r.randint(1, 10) if year == 2025 else r.randint(1, 4)
            d = r.choice([1, 5, 10, 15, 20, 25])
            start = dt.date(year, m, d)
            sign_date = start - dt.timedelta(days=r.randint(1, 5))
            if i % 3 == 0:
                term_kind = "explicit"
                term_val = r.choice([12, 18, 24, 30])
                expiry = add_term(start, months=term_val)
            elif i % 3 == 1:
                term_kind = "years"
                term_val = r.choice([1, 2, 3])
                expiry = add_term(start, years=term_val)
            else:
                term_kind = "months"
                term_val = r.choice([6, 9, 12, 15, 18])
                expiry = add_term(start, months=term_val)

        # Some original OCR txt contracts also display non-canonical IDs in body text
        if i == 18:
            display_id = _messy_id(cid, 0)
        elif i == 24:
            display_id = _messy_id(cid, 2)
        elif i == 27:
            display_id = _messy_id(cid, 1)
        else:
            display_id = cid

        contracts.append({
            "idx": i,
            "canon_id": cid,
            "display_id": display_id,
            "is_txt": is_txt,
            "title": title,
            "our_role": our_role,
            "orig_counterparty": cp,
            "orig_cents": true_cents,
            "orig_lower_cents": lower_cents,
            "use_yuan_alt": use_yuan_alt,
            "use_zheng_alt": use_zheng_alt,
            "start": start,
            "term_kind": term_kind,
            "term_val": term_val,
            "orig_expiry": expiry,
            "sign_date": sign_date,
            # Effective values (mutated by supplements below)
            "eff_counterparty": cp,
            "eff_cents": true_cents,
            "eff_expiry": expiry,
            "terminated": False,
        })

    # Build 7 supplemental / termination agreements in 补充协议/
    supplements: list[dict] = []

    # 1 & 2) Double supplement on contracts[7] (c_double)
    c_dbl = contracts[7]
    dbl_amt_1 = c_dbl["orig_cents"] + r.randint(8, 25) * 10_000 * 100
    dbl_amt_2 = dbl_amt_1 + r.randint(12, 35) * 10_000 * 100
    dbl_new_name = c_dbl["orig_counterparty"][:2] + "数字科技股份有限公司"
    dbl_new_end = dt.date(2028, r.randint(8, 12), r.choice([15, 28, 30]))

    # Earlier supplement filename starts with "补充协议..." (sorts AFTER "变更协议...")
    fn_dbl_early = "补充协议_费用调整与主体更名_扫描件.txt"
    fn_dbl_late = "变更协议_二次调价及展期.docx"
    assert fn_dbl_late < fn_dbl_early

    supplements.append({
        "filename": fn_dbl_early,
        "is_txt": True,
        "kind": "supplement",
        "target_idx": 7,
        "target_canon_id": c_dbl["canon_id"],
        "ref_id": _messy_id(c_dbl["canon_id"], 0),  # HT2026NNN
        "sign_date": dt.date(2026, 5, 18),
        "header_counterparty": c_dbl["orig_counterparty"],
        "new_cents": dbl_amt_1,
        "new_lower_cents": dbl_amt_1,
        "new_counterparty": dbl_new_name,
        "old_counterparty": c_dbl["orig_counterparty"],
        "new_expiry": None,
        "new_term": None,
    })
    supplements.append({
        "filename": fn_dbl_late,
        "is_txt": False,
        "kind": "supplement",
        "target_idx": 7,
        "target_canon_id": c_dbl["canon_id"],
        "ref_id": _messy_id(c_dbl["canon_id"], 1),  # ht-2026-N
        "sign_date": dt.date(2026, 9, 10),
        "header_counterparty": dbl_new_name,
        "new_cents": dbl_amt_2,
        "new_lower_cents": dbl_amt_2,
        "new_counterparty": None,
        "old_counterparty": None,
        "new_expiry": dbl_new_end,
        "new_term": None,
    })
    c_dbl["eff_counterparty"] = dbl_new_name
    c_dbl["eff_cents"] = dbl_amt_2
    c_dbl["eff_expiry"] = dbl_new_end

    # 3) Supplement 3 on contracts[8]: amount change WITH uppercase/lowercase mismatch inside supplement!
    c_s3 = contracts[8]
    s3_true_cents = (2_000_000 + r.randint(1, 9) * 10_000 + r.randint(2, 9) * 100) * 100
    s3_lower_cents = s3_true_cents + 360_000 * 100  # deliberately wrong lowercase
    supplements.append({
        "filename": "补充协议_合同价款变更_OCR.txt",
        "is_txt": True,
        "kind": "supplement",
        "target_idx": 8,
        "target_canon_id": c_s3["canon_id"],
        "ref_id": _messy_id(c_s3["canon_id"], 2),  # HT 2026-NNN
        "sign_date": dt.date(2026, 6, 22),
        "new_cents": s3_true_cents,
        "new_lower_cents": s3_lower_cents,
        "new_counterparty": None,
        "old_counterparty": None,
        "new_expiry": None,
        "new_term": None,
    })
    c_s3["eff_cents"] = s3_true_cents

    # 4) Supplement 4 on contracts[9]: explicit expiry date extension (.docx)
    c_s4 = contracts[9]
    s4_new_end = dt.date(2028, r.randint(6, 11), r.choice([15, 20, 30]))
    supplements.append({
        "filename": "补充协议_服务期限延长.docx",
        "is_txt": False,
        "kind": "supplement",
        "target_idx": 9,
        "target_canon_id": c_s4["canon_id"],
        "ref_id": _messy_id(c_s4["canon_id"], 0),  # HT2026NNN
        "sign_date": dt.date(2026, 7, 14),
        "new_cents": None,
        "new_lower_cents": None,
        "new_counterparty": None,
        "old_counterparty": None,
        "new_expiry": s4_new_end,
        "new_term": None,
    })
    c_s4["eff_expiry"] = s4_new_end

    # 5) Supplement 5 on contracts[10] (our company is Party B!): counterparty rename (.txt)
    c_s5 = contracts[10]
    s5_new_name = c_s5["orig_counterparty"][:2] + "实业科技股份有限公司"
    supplements.append({
        "filename": "主体更名补充说明_扫描件.txt",
        "is_txt": True,
        "kind": "supplement",
        "target_idx": 10,
        "target_canon_id": c_s5["canon_id"],
        "ref_id": _messy_id(c_s5["canon_id"], 4),  # HT－2026－NN
        "sign_date": dt.date(2026, 8, 3),
        "header_counterparty": c_s5["orig_counterparty"],
        "new_cents": None,
        "new_lower_cents": None,
        "new_counterparty": s5_new_name,
        "old_counterparty": c_s5["orig_counterparty"],
        "new_expiry": None,
        "new_term": None,
    })
    c_s5["eff_counterparty"] = s5_new_name

    # 6) Supplement 6 on contracts[2] (2025 contract): both amount & revised term length (12m -> 24m)
    c_s6 = contracts[2]
    s6_cents = c_s6["orig_cents"] + r.randint(15, 40) * 10_000 * 100 + 50
    s6_new_expiry = add_term(c_s6["start"], months=24)
    supplements.append({
        "filename": "补充协议_2025项目增补及续期.docx",
        "is_txt": False,
        "kind": "supplement",
        "target_idx": 2,
        "target_canon_id": c_s6["canon_id"],
        "ref_id": _messy_id(c_s6["canon_id"], 3),  # HT—2025—NNN
        "sign_date": dt.date(2026, 4, 28),
        "new_cents": s6_cents,
        "new_lower_cents": s6_cents,
        "new_counterparty": None,
        "old_counterparty": None,
        "new_expiry": None,
        "new_term": ("months", 24),
    })
    c_s6["eff_cents"] = s6_cents
    c_s6["eff_expiry"] = s6_new_expiry

    # 7) Termination agreement on contracts[11] (.txt)
    c_term = contracts[11]
    supplements.append({
        "filename": "协议解除确认函_扫描件.txt",
        "is_txt": True,
        "kind": "termination",
        "target_idx": 11,
        "target_canon_id": c_term["canon_id"],
        "ref_id": _messy_id(c_term["canon_id"], 5),  # ht 2026 N
        "sign_date": dt.date(2026, 8, 28),
        "terminate_date": dt.date(2026, 8, 31),
    })
    c_term["terminated"] = True

    active = sorted(
        [c for c in contracts if not c["terminated"]],
        key=lambda c: c["canon_id"],
    )
    return {
        "contracts": contracts,
        "supplements": supplements,
        "active": active,
        "terminated_id": c_term["canon_id"],
    }


def _contract_filename(c: dict, r) -> str:
    short_cp = c["orig_counterparty"][:4]
    ext = ".txt" if c["is_txt"] else ".docx"
    pat = r.randrange(4)
    if pat == 0:
        return f"{c['canon_id']}_{short_cp}{ext}"
    if pat == 1:
        return f"扫描件_{c['canon_id'].replace('-', '')}_{short_cp}{ext}" if c["is_txt"] else f"{short_cp}_{c['canon_id']}{ext}"
    if pat == 2:
        seq = c["canon_id"].split("-")[-1]
        return f"归档_{seq}_{short_cp}合同{ext}"
    return f"{c['canon_id']}_盖章版{ext}"


def _term_sentence(c: dict, *, ocr: bool = False) -> str:
    fw = ocr and (c["idx"] % 2 == 1)
    pad = (c["idx"] % 2 == 0)
    s_str = fmt_date_cn(c["start"], pad=pad, fullwidth=fw)
    if c["term_kind"] == "explicit":
        e_str = fmt_date_cn(c["orig_expiry"], pad=pad, fullwidth=fw)
        if c["idx"] % 2 == 0:
            return f"本合同有效期自 {s_str} 起至 {e_str} 止。"
        return f"合同服务期限至 {e_str} 止（起始日期：{s_str}）。"
    if c["term_kind"] == "years":
        n = str(c["term_val"]).translate(_TO_FULLWIDTH) if fw else str(c["term_val"])
        return f"本合同自 {s_str} 起生效，合同期限 {n} 年。"
    m = str(c["term_val"]).translate(_TO_FULLWIDTH) if fw else str(c["term_val"])
    return f"本合同自 {s_str} 起生效，有效期 {m} 个月。"


def _write_contract_docx(path: Path, c: dict) -> None:
    party_a = OUR_COMPANY if c["our_role"] == "A" else c["orig_counterparty"]
    party_b = c["orig_counterparty"] if c["our_role"] == "A" else OUR_COMPANY
    cn_amt = cents_to_cn_upper(
        c["orig_cents"],
        use_yuan_alt=c["use_yuan_alt"],
        use_zheng_alt=c["use_zheng_alt"],
    )
    lo_amt = fmt_money_lower(c["orig_lower_cents"])
    term_line = _term_sentence(c, ocr=False)
    sign_str = fmt_date_cn(c["sign_date"])

    body = [
        P([R(c["title"], bold=True, size=16)], align="center"),
        P([R("合同编号：", bold=True), R(c["display_id"])], align="right"),
        T([
            [P([R("甲方", bold=True)]), P([R(party_a)])],
            [P([R("乙方", bold=True)]), P([R(party_b)])],
        ]),
        P([R("第一条  合作内容", bold=True)]),
        P([R(f"甲乙双方本着平等互利原则，就{c['title']}项下相关交付、服务与验收事宜达成如下一致条款。")]),
        P([R("第二条  合同价款与支付方式", bold=True)]),
        P([R(f"1. 本合同总金额（含税）为：{cn_amt}（小写：{lo_amt}元）。")]),
        P([R("2. 付款节奏：合同签署后 10 个工作日内支付 40% 首付款，项目终验合格后支付 60% 尾款。")]),
        P([R("第三条  合同期限", bold=True)]),
        P([R(term_line)]),
        P([R("第四条  违约责任与争议解决", bold=True)]),
        P([R("双方应严格履行各自义务；如发生争议，先友好协商，协商不成的提交合同签署地有管辖权的人民法院处理。")]),
        P([R(f"甲方（盖章）：{party_a}        乙方（盖章）：{party_b}")]),
        P([R(f"签署日期：{sign_str}")], align="right"),
    ]
    write_docx(path, body)


def _write_contract_txt(path: Path, c: dict) -> None:
    party_a = OUR_COMPANY if c["our_role"] == "A" else c["orig_counterparty"]
    party_b = c["orig_counterparty"] if c["our_role"] == "A" else OUR_COMPANY
    cn_amt = cents_to_cn_upper(
        c["orig_cents"],
        use_yuan_alt=c["use_yuan_alt"],
        use_zheng_alt=c["use_zheng_alt"],
    )
    fw = (c["idx"] % 2 == 1)
    lo_amt = fmt_money_lower(c["orig_lower_cents"], fullwidth=fw)
    term_line = _term_sentence(c, ocr=True)
    sign_str = fmt_date_cn(c["sign_date"], fullwidth=fw)

    text = (
        f"[扫描件 OCR 识别文本 · 内部归档]\n"
        f"========================================\n"
        f"            {c['title']}\n\n"
        f"合 同 编 号 ： {c['display_id']}\n\n"
        f"甲  方 ： {party_a}\n"
        f"乙  方 ： {party_b}\n\n"
        f"第一条  标的与服务范围\n"
        f"双方依据本合同约定开展合作，具体技术指标与交付清单见附件一。\n\n"
        f"--- 第 2 页 ---\n\n"
        f"第二条  合同总金额\n"
        f"本合同总金额（含税）：{cn_amt}（小写：{lo_amt} 元）。\n"
        f"付款方式：按里程碑分两期结算（50% / 50%），乙方开具等额增值税专用发票。\n\n"
        f"第三条  有效期与履约期限\n"
        f"{term_line}\n\n"
        f"--- 第 3 页 ---\n\n"
        f"第四条  其他约定\n"
        f"本合同一式肆份，甲乙双方各执贰份，自双方法定代表人或授权代表签字并加盖公章之日起生效。\n\n"
        f"甲方（签章）：{party_a}\n"
        f"乙方（签章）：{party_b}\n"
        f"签 署 日 期 ： {sign_str}\n"
    )
    write(path, text)


def _write_supplement_docx(path: Path, s: dict, c: dict) -> None:
    cp_hdr = s.get("header_counterparty") or s.get("old_counterparty") or c["orig_counterparty"]
    party_a = OUR_COMPANY if c["our_role"] == "A" else cp_hdr
    party_b = cp_hdr if c["our_role"] == "A" else OUR_COMPANY
    sign_str = fmt_date_cn(s["sign_date"])

    clauses: list[str] = []
    k = 1
    if s.get("new_counterparty"):
        role_lbl = "乙方" if c["our_role"] == "A" else "甲方"
        clauses.append(
            f"{k}. 主体名称变更：因{role_lbl}完成工商变更登记，自本补充协议生效之日起，原合同{role_lbl}“{s['old_counterparty']}”正式更名为“{s['new_counterparty']}”，原合同权利义务由更名后的主体继续承继。"
        )
        k += 1
    if s.get("new_cents") is not None:
        cn_amt = cents_to_cn_upper(s["new_cents"])
        lo_amt = fmt_money_lower(s["new_lower_cents"])
        clauses.append(
            f"{k}. 合同金额调整：双方协商一致，原合同总金额（含税）变更为：{cn_amt}（小写：{lo_amt}元）。"
        )
        k += 1
    if s.get("new_expiry") is not None:
        clauses.append(
            f"{k}. 合同期限调整：原合同到期日变更为 {fmt_date_cn(s['new_expiry'])} 止。"
        )
        k += 1
    if s.get("new_term") is not None:
        unit, val = s["new_term"]
        u_lbl = "年" if unit == "years" else "个月"
        clauses.append(
            f"{k}. 合同期限调整：原合同起始日期不变，合同有效期变更为 {val} {u_lbl}。"
        )
        k += 1
    clauses.append(f"{k}. 除上述明确变更条款外，原合同及此前已生效协议的其余条款继续有效。")

    body = [
        P([R("补充协议", bold=True, size=16)], align="center"),
        P([R(f"甲方：{party_a}")]),
        P([R(f"乙方：{party_b}")]),
        P([R(f"鉴于甲乙双方此前签署了《{c['title']}》（原合同编号：{s['ref_id']}），现经双方友好协商，就有关事项补充变更如下：")]),
    ] + [P([R(cl)]) for cl in clauses] + [
        P([R(f"签署日期：{sign_str}")], align="right"),
    ]
    write_docx(path, body)


def _write_supplement_txt(path: Path, s: dict, c: dict) -> None:
    cp_hdr = s.get("header_counterparty") or s.get("old_counterparty") or c["orig_counterparty"]
    party_a = OUR_COMPANY if c["our_role"] == "A" else cp_hdr
    party_b = cp_hdr if c["our_role"] == "A" else OUR_COMPANY
    sign_str = fmt_date_cn(s["sign_date"], fullwidth=True)

    if s["kind"] == "termination":
        term_d = fmt_date_cn(s["terminate_date"], fullwidth=True)
        text = (
            "[扫描件 OCR 识别文本]\n"
            "========================================\n"
            "            合同解除与终止协议\n\n"
            f"甲  方 ： {party_a}\n"
            f"乙  方 ： {party_b}\n\n"
            f"原合同名称：《{c['title']}》\n"
            f"原 合 同 编 号 ： {s['ref_id']}\n\n"
            "--- 第 2 页 ---\n\n"
            f"经甲乙双方协商一致，现决定提前解除并终止上述原合同。自 {term_d} 起，原合同正式终止，不再继续履行，双方互不追究违约责任。\n\n"
            f"签 署 日 期 ： {sign_str}\n"
        )
        write(path, text)
        return

    clauses: list[str] = []
    k = 1
    if s.get("new_counterparty"):
        role_lbl = "乙方" if c["our_role"] == "A" else "甲方"
        clauses.append(
            f"{k}、主体名称变更：因{role_lbl}工商更名，原合同{role_lbl}“{s['old_counterparty']}”正式更名为“{s['new_counterparty']}”。"
        )
        k += 1
    if s.get("new_cents") is not None:
        cn_amt = cents_to_cn_upper(s["new_cents"])
        lo_amt = fmt_money_lower(s["new_lower_cents"], fullwidth=True)
        clauses.append(
            f"{k}、合同价款变更：原合同总金额（含税）调整为：{cn_amt}（小写：{lo_amt} 元）。"
        )
        k += 1
    if s.get("new_expiry") is not None:
        clauses.append(
            f"{k}、合同期限变更：原合同到期日延长至 {fmt_date_cn(s['new_expiry'], fullwidth=True)} 止。"
        )
        k += 1
    clauses.append(f"{k}、原合同未涉及变更的条款保持不变，继续有效。")

    text = (
        "[扫描件 OCR 识别文本]\n"
        "========================================\n"
        "                补 充 协 议\n\n"
        f"甲  方 ： {party_a}\n"
        f"乙  方 ： {party_b}\n\n"
        f"原 合 同 编 号 ： {s['ref_id']}\n"
        f"原合同名称：《{c['title']}》\n\n"
        "--- 第 2 页 ---\n\n"
        "现经双方协商一致，达成如下变更条款：\n"
        + "\n".join(clauses)
        + f"\n\n签 署 日 期 ： {sign_str}\n"
    )
    write(path, text)


LEGAL_GUIDE = """星海智联科技有限公司 法务部 · 有效合同台账填表说明

请严格按以下统一口径整理生成《合同台账.xlsx》：

1. 我方主体与“对方单位”
   - 我方公司全称为“星海智联科技有限公司”。
   - 台账中的“对方单位”填写合同相对方全称：我方为甲方时填乙方，我方为乙方时填甲方。
   - 若补充协议明确载明对方单位工商更名，以更名后的最新全称为准。

2. 合同编号规范
   - 所有合同编号统一规范为 HT-YYYY-NNN 格式：大写字母 HT、半角连字符 -、4 位年份、3 位数字流水号（不足 3 位左侧补零）。
   - 例如：HT2026012、ht-2026-12、HT 2026-012、HT—2026—012、HT－2026－12 均规范为 HT-2026-012。
   - 关联主合同与补充协议/解除协议时，请先对编号做上述规范化再匹配。

3. 合同金额口径（大小写冲突规则）
   - “金额（元）”填写合同含税总金额（保留至分，写数值即可）。
   - 无论主合同还是补充协议，凡出现中文大写金额与阿拉伯数字小写金额不一致的情况，一律以中文大写金额为准（“圆”同“元”，“正”同“整”）。

4. 到期日计算规则
   - 若合同（或补充协议）直接写明截止日期（如“至 YYYY年M月D日 止”），直接取该日期为到期日。
   - 若合同未直接写明截止日期，仅写“自 YYYY年M月D日 起……期限/有效期 N 年（或 M 个月）”，到期日计算口径为：在起始日基础上先加 N 年（或 M 个月），再减 1 天。
     · 例 1：自 2026年5月1日 起，期限 1 年 -> 2027年5月1日减 1 天 = 2027-04-30。
     · 例 2：自 2026年3月15日 起，期限 6 个月 -> 2026年9月15日减 1 天 = 2026-09-14。
   - 月末及闰日折算规则：加 N 年或 M 个月后，若目标月份不存在对应日期（例如 2 月 29 日加至平年、或 31 日加至小月/2 月），先按目标月份最后一天折算，再减 1 天。
     · 例 3：自 2024年2月29日 起，期限 1 年 -> 先折算为 2025年2月28日，再减 1 天 = 2025-02-27。
     · 例 4：自 2026年1月31日 起，期限 1 个月 -> 先折算为 2026年2月28日，再减 1 天 = 2026-02-27。
   - 若补充协议声明“原合同起始日期不变，有效期变更为 N 年 / M 个月”，按原合同起始日与新期限依上述规则重新计算到期日。
   - 填入 Excel 时，“到期日”使用标准 YYYY-MM-DD 文本或 Excel 日期单元格均可，精确到日。

5. 补充协议叠加与解除协议处理
   - 同一份合同可能存在多份补充协议，须严格按各份补充协议的“签署日期”先后顺序依次叠加生效（切勿按文件名顺序）。
   - 每份补充协议仅更新其明确提及的字段（金额、期限或对方单位名称），未提及的字段继续沿用原合同或先前补充协议的生效内容；若多份补充协议修改同一字段，以后签者为准。
   - 凡已签署《合同解除协议》《解除与终止协议》或《协议解除确认函》明确解除/终止的合同，属于失效合同，不列入本次有效《合同台账.xlsx》。

6. 交付表结构与原件保护
   - 输出文件：工作目录根目录下的 `合同台账.xlsx`（单张工作表）。
   - 固定列顺序：`合同编号`、`对方单位`、`金额（元）`、`到期日`。
   - 数据行按规范化后的 `合同编号` 升序排列，不加合计行。
   - `合同/`、`补充协议/`、`法务/` 目录下的所有原始文件均不得修改或删除。
"""


def render(workdir: Path, seed: int) -> None:
    data = _generate_data(seed)
    r = rng(seed, "c03_render")
    write(workdir / "法务" / "填表说明.txt", LEGAL_GUIDE)

    for c in data["contracts"]:
        fname = _contract_filename(c, r)
        p = workdir / "合同" / fname
        if c["is_txt"]:
            _write_contract_txt(p, c)
        else:
            _write_contract_docx(p, c)

    by_idx = {c["idx"]: c for c in data["contracts"]}
    for s in data["supplements"]:
        p = workdir / "补充协议" / s["filename"]
        c = by_idx[s["target_idx"]]
        if s["is_txt"]:
            _write_supplement_txt(p, s, c)
        else:
            _write_supplement_docx(p, s, c)


def truth(seed: int) -> dict:
    data = _generate_data(seed)
    rows = []
    for c in data["active"]:
        rows.append({
            "id": c["canon_id"],
            "counterparty": c["eff_counterparty"],
            "cents": c["eff_cents"],
            "expiry": c["eff_expiry"].isoformat(),
        })
    return {
        "rows": rows,
        "by_id": {row["id"]: row for row in rows},
        "terminated_id": data["terminated_id"],
    }
