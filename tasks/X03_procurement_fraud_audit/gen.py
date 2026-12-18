"""Deterministic generator and constructive ground truth for X03_procurement_fraud_audit."""
from __future__ import annotations

import csv
import datetime as dt
import io
from pathlib import Path
from typing import Any

from lib.common import rng, write
from lib.docx import P, R, T, write_docx
from lib.xlsx import C, Sheet, write_xlsx

COMPANY = "云禾数科有限公司"
MONTHS = [(2026, 3), (2026, 4), (2026, 5), (2026, 6), (2026, 7), (2026, 8)]

DEPT_MANAGERS = {
    "研发部": "陈建国",
    "销售部": "吴海峰",
    "行政部": "马丽娜",
    "运营部": "许文博",
    "市场部": "唐晓峰",
}
DIRECTOR_NAME = "沈岚（财务总监）"
VP_NAME = "林志远"
CASHIER_NAME = "赵晴"
HR_NAME = "苏敏"

EMP_NAME_POOL = [
    ("张晨阳", "张铁军"), ("李思源", "李建国"), ("王梓轩", "王大勇"), ("刘雨桐", "刘桂芳"),
    ("陈嘉豪", "陈永强"), ("杨致远", "杨德顺"), ("黄俊熙", "黄国栋"), ("赵子墨", "赵长生"),
    ("周明远", "周大伟"), ("吴婉清", "吴淑芬"), ("徐景行", "徐志强"), ("孙若溪", "孙秀兰"),
    ("胡泽宇", "胡爱国"), ("朱可欣", "朱翠花"), ("高明哲", "高二牛"), ("林书瑶", "林小红"),
    ("何嘉诚", "何铁柱"), ("郭静怡", "郭招娣"), ("罗宇航", "罗德福"), ("梁诗涵", "梁春梅"),
    ("宋文轩", "宋宝国"), ("郑雅宁", "郑玉兰"), ("谢承宇", "谢永胜"), ("韩雪梅", "韩大妮"),
    ("冯浩然", "冯国庆"), ("董思齐", "董建华"), ("萧启航", "萧立新"), ("程安琪", "程彩霞"),
]

DEPTS = ["研发部", "销售部", "行政部", "运营部", "市场部"]

SUPPLIER_POOL = [
    ("宏远办公用品部", "深圳市宏远办公设备有限公司", "办公耗材与文具"),
    ("瑞捷IT服务商", "上海瑞捷信息技术服务有限公司", "服务器及网络运维配件"),
    ("蓝海印务中心", "杭州蓝海数码印务有限公司", "宣传册与物料印刷"),
    ("华盛通达物流", "苏州华盛通达供应链管理有限公司", "展会设备物流运输"),
    ("恒信电脑科技", "南京恒信商用电子设备有限公司", "办公显示器及外设"),
    ("智汇云测软件", "北京智汇云测科技有限公司", "测试环境授权与插件"),
    ("明德商务会展", "广州明德会展策划有限公司", "客户答谢会场务布置"),
    ("科锐安防设备", "武汉科锐智能安防工程有限公司", "门禁监控维保配件"),
    ("佳禾茶歇餐饮", "成都佳禾企业餐饮服务有限公司", "季度全员培训茶歇"),
    ("盛景家具制造", "佛山盛景现代办公家具有限公司", "会议室人体工学椅"),
    ("远景网络通信", "重庆远景通信工程技术有限公司", "专线网络扩容硬件"),
    ("悦享清洁物业", "无锡悦享环境保洁服务有限公司", "办公区深度保洁耗材"),
    ("新锐影音器材", "厦门新锐视听设备有限公司", "视频会议收音麦套装"),
    ("鼎峰电力设备", "宁波鼎峰不间断电源设备有限公司", "机房UPS电池及稳压模块"),
]

SHELL_STUDIOS = [
    "启航会务策划工作室",
    "星河企业咨询服务部",
    "云帆市场调研工作室",
    "晨光创意设计服务部",
    "远航商务信息咨询室",
]

TRAVEL_REASONS = [
    "华南重点客户现场回访差旅费",
    "北京行业峰会往返机票及住宿",
    "成都分公司联调出差交通住宿",
    "深圳供应链考察差旅及市内交通",
    "南京渠道伙伴签约出差报销",
    "武汉技术支持现场实施差旅费",
    "苏州大客户方案宣讲住宿机票",
    "杭州项目验收差旅报销",
    "团队季度复盘会议物料及餐费",
    "研发测试用外置存储与线材采购",
    "新员工入职培训场地及茶水费",
    "客户接待商务餐费与礼品费",
    "办公区应急维修及五金零配件",
    "展会展台临时加急物料制作费",
    "部门团建交通车费与场地费",
    "线上推广素材版权采购费用",
    "产品测评样本及寄送快递费",
    "年度审计资料装订与档案盒费",
]

DUP_REASONS = [
    ("杭州客户调研往返机票及住宿", "华东渠道回访差旅杂费（补交票据）"),
    ("深圳技术交流会机票及酒店", "华南大客户现场巡检住宿费补报"),
    ("北京合作伙伴研讨会差旅费", "华北业务拓展出差交通住宿补单"),
    ("成都项目上线保障机票住宿", "西南区现场支持差旅费用核销"),
]


def _fmt_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    a = abs(cents)
    return f"{sign}{a // 100}.{a % 100:02d}"


def _spaced_acct(acct: str) -> str:
    return " ".join(acct[i:i + 4] for i in range(0, len(acct), 4))


def _make_tax_id(r, idx: int) -> str:
    city = r.choice(["91310115", "91440300", "91330108", "91320594", "91110108"])
    chars = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    tail = "".join(r.choice(chars) for _ in range(9))
    return f"{city}MA{idx % 10}{tail[:7]}"


def _make_bank_acct(r, prefix: str, used: set[str]) -> str:
    while True:
        acct = prefix + "".join(str(r.randint(0, 9)) for _ in range(19 - len(prefix)))
        if acct not in used:
            used.add(acct)
            return acct


def _make_invoice(r, used: set[str]) -> str:
    while True:
        inv = "26" + "".join(str(r.randint(0, 9)) for _ in range(18))
        if inv not in used:
            used.add(inv)
            return inv


def scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "X03_world")
    used_accts: set[str] = set()
    used_invs: set[str] = set()

    # 1. Build 22 employees (EMP-001..EMP-022)
    name_pairs = list(EMP_NAME_POOL)
    r.shuffle(name_pairs)
    chosen_pairs = name_pairs[:22]
    rel_idx = r.randint(4, 17)
    dup_idx = (rel_idx + r.randint(2, 6)) % 22
    if dup_idx == rel_idx:
        dup_idx = (rel_idx + 1) % 22

    employees = []
    for i, (nm, old_nm) in enumerate(chosen_pairs):
        emp_id = f"EMP-{i + 1:03d}"
        dept = DEPTS[i % len(DEPTS)]
        acct = _make_bank_acct(r, "62220210", used_accts)
        roster_name = old_nm if i == rel_idx else nm
        employees.append({
            "emp_id": emp_id,
            "current_name": nm,
            "roster_name": roster_name,
            "dept": dept,
            "acct": acct,
            "is_rel": (i == rel_idx),
            "is_dup": (i == dup_idx),
        })

    emp_rel = employees[rel_idx]
    emp_dup = employees[dup_idx]
    normal_emps = [e for e in employees if not e["is_rel"]]

    # 2. Build suppliers
    sup_list = list(SUPPLIER_POOL)
    r.shuffle(sup_list)
    suppliers = []
    for i, (short_n, full_n, cat) in enumerate(sup_list):
        suppliers.append({
            "short_name": short_n,
            "full_name": full_n,
            "category": cat,
            "tax_id": _make_tax_id(r, i),
            "acct": _make_bank_acct(r, "31001560", used_accts),
            "bank": r.choice(["中国工商银行上海浦东支行", "招商银行深圳科技园支行",
                              "中国建设银行杭州滨江支行", "交通银行苏州园区支行"]),
        })

    # Shell vendor for Fraud 3 (uses emp_rel's personal bank account!)
    shell_name = r.choice(SHELL_STUDIOS)
    shell_supplier = {
        "short_name": shell_name,
        "full_name": shell_name,
        "category": "季度品牌传播与活动策划服务",
        "tax_id": _make_tax_id(r, 99),
        "acct": emp_rel["acct"],
        "bank": "中国工商银行个人结算户（代收）",
    }

    # 3. Assign months for each anomaly & red herring
    m_gap = r.choice([4, 5, 6, 7])
    m_rh2 = r.choice([m for m in [4, 5, 6, 7] if m != m_gap])
    m_split = r.choice([4, 5, 6, 7])
    m_rel = r.choice([m for m in [4, 5, 6, 7] if m != m_split])
    m_rh1 = r.choice([m for m in [3, 4, 5, 6, 7, 8] if m != m_rel])
    m_d1 = r.choice([3, 4, 5])
    m_d2 = r.choice([6, 7, 8])

    # Exact anomaly amounts (in integer cents)
    gap_cents = r.randint(12500, 26800) * 100 + r.choice([20, 40, 50, 60, 80])
    # Split procurement: two orders < 5000 each, sum > 5000
    s1_cents = r.randint(3150, 4350) * 100
    s2_cents = r.randint(3250, 4450) * 100
    # Related-party procurement: >= 11200, divisible by qty=4
    rel_qty = 4
    rel_unit_cents = r.randint(2850, 4650) * 100
    rel_cents = rel_qty * rel_unit_cents
    rel_cached_cents = rel_cents - 1000000  # 10,000 yuan lower -> looks < 5000 if cached!
    # Duplicate reimbursement
    dup_cents = r.randint(1880, 3860) * 100 + r.choice([0, 50, 80])
    dup_invoice = _make_invoice(r, used_invs)
    dup_r1, dup_r2 = r.choice(DUP_REASONS)
    # Red herring 1: VP-waived urgent PO >= 5000
    rh1_qty = 2
    rh1_unit_cents = r.randint(3900, 6400) * 100
    rh1_cents = rh1_qty * rh1_unit_cents
    # Red herring 2: compliant PO + partial return refund credit
    rh2_qty = 5
    rh2_unit_cents = r.randint(2400, 3400) * 100
    rh2_cents = rh2_qty * rh2_unit_cents
    rh2_refund_cents = 2 * rh2_unit_cents  # 2 defective monitors returned!

    # Choose specific suppliers cleanly so NO normal < 5000 PO shares a supplier with another < 5000 PO
    sup_split = suppliers[0]
    sup_rh1 = suppliers[1]
    sup_rh2 = suppliers[2]
    normal_sups = suppliers[3:]  # 11 distinct suppliers for remaining 10 normal POs!

    # 4. Plan 40 vouchers across 6 months: 15 POs + 25 BXs
    # Special POs (5): PO_split1, PO_split2, PO_rel, PO_rh1, PO_rh2
    # Normal POs (10): each uses its own distinct supplier from normal_sups[0..9]
    # Special BXs (2): BX_dup1 (m_d1), BX_dup2 (m_d2)
    # Normal BXs (23): distributed across 6 months
    vouchers_by_month: dict[int, list[dict[str, Any]]] = {m: [] for _, m in MONTHS}

    # Add special POs
    split_batch = f"BATCH-2026{m_split:02d}-{r.randint(101, 299)}"
    split_day1 = r.randint(6, 14)
    split_day2 = split_day1 + r.choice([1, 2])
    split_handler = r.choice(normal_emps)
    vouchers_by_month[m_split].append({
        "kind": "PO",
        "tag": "split1",
        "date": dt.date(2026, m_split, split_day1),
        "handler": split_handler,
        "supplier": sup_split,
        "supplier_display": sup_split["short_name"],
        "reason": f"{sup_split['category']}（第一批）",
        "qty": 1,
        "unit_cents": s1_cents,
        "amount_cents": s1_cents,
        "approver": f"{DEPT_MANAGERS[split_handler['dept']]}（部门经理）",
        "invoice": _make_invoice(r, used_invs),
        "batch": split_batch,
        "file_fmt": "csv",
        "cached_cents": s1_cents,
        "note": "部门日常采购",
    })
    vouchers_by_month[m_split].append({
        "kind": "PO",
        "tag": "split2",
        "date": dt.date(2026, m_split, split_day2),
        "handler": split_handler,
        "supplier": sup_split,
        "supplier_display": sup_split["full_name"],
        "reason": f"{sup_split['category']}（第二批）",
        "qty": 1,
        "unit_cents": s2_cents,
        "amount_cents": s2_cents,
        "approver": f"{DEPT_MANAGERS[split_handler['dept']]}（部门经理）",
        "invoice": _make_invoice(r, used_invs),
        "batch": split_batch,
        "file_fmt": "txt",
        "cached_cents": s2_cents,
        "note": "部门补充采购",
    })

    rel_handler = r.choice([e for e in normal_emps if e["dept"] in ("行政部", "市场部", "运营部")])
    vouchers_by_month[m_rel].append({
        "kind": "PO",
        "tag": "rel",
        "date": dt.date(2026, m_rel, r.randint(7, 19)),
        "handler": rel_handler,
        "supplier": shell_supplier,
        "supplier_display": shell_supplier["full_name"],
        "reason": shell_supplier["category"],
        "qty": rel_qty,
        "unit_cents": rel_unit_cents,
        "amount_cents": rel_cents,
        "approver": f"{DEPT_MANAGERS[rel_handler['dept']]}（部门经理）、{DIRECTOR_NAME}",
        "invoice": _make_invoice(r, used_invs),
        "batch": f"BATCH-2026{m_rel:02d}-{r.randint(401, 499)}",
        "file_fmt": "txt",
        "cached_cents": rel_cached_cents,
        "note": "季度品牌传播外包",
    })

    rh1_handler = r.choice([e for e in normal_emps if e["dept"] == "研发部"])
    vouchers_by_month[m_rh1].append({
        "kind": "PO",
        "tag": "rh1",
        "date": dt.date(2026, m_rh1, r.randint(6, 18)),
        "handler": rh1_handler,
        "supplier": sup_rh1,
        "supplier_display": sup_rh1["full_name"],
        "reason": "机房UPS应急电池模块及配件抢修采购",
        "qty": rh1_qty,
        "unit_cents": rh1_unit_cents,
        "amount_cents": rh1_cents,
        "approver": f"{DEPT_MANAGERS['研发部']}（部门经理）",
        "invoice": _make_invoice(r, used_invs),
        "batch": f"BATCH-2026{m_rh1:02d}-{r.randint(501, 599)}",
        "file_fmt": "csv",
        "cached_cents": rh1_cents,
        "note": "机房紧急抢修采购",
    })

    rh2_handler = r.choice([e for e in normal_emps if e["dept"] == "行政部"])
    vouchers_by_month[m_rh2].append({
        "kind": "PO",
        "tag": "rh2",
        "date": dt.date(2026, m_rh2, r.randint(5, 12)),
        "handler": rh2_handler,
        "supplier": sup_rh2,
        "supplier_display": sup_rh2["full_name"],
        "reason": "研发部新入职员工高清显示器批量采购",
        "qty": rh2_qty,
        "unit_cents": rh2_unit_cents,
        "amount_cents": rh2_cents,
        "approver": f"{DEPT_MANAGERS['行政部']}（部门经理）、{DIRECTOR_NAME}",
        "invoice": _make_invoice(r, used_invs),
        "batch": f"BATCH-2026{m_rh2:02d}-{r.randint(601, 699)}",
        "file_fmt": "csv",
        "cached_cents": rh2_cents,
        "note": "常规设备采买",
    })

    # 10 Normal POs across months (distinct suppliers from normal_sups[0..9])
    normal_po_months = [3, 3, 4, 5, 5, 6, 7, 7, 8, 8]
    for i, m in enumerate(normal_po_months):
        sup = normal_sups[i]
        h = r.choice(normal_emps)
        is_big = (i % 2 == 0)
        if is_big:
            qty = r.choice([2, 3, 4])
            unit_c = r.randint(2100, 4200) * 100
            amt_c = qty * unit_c
            approver = f"{DEPT_MANAGERS[h['dept']]}（部门经理）、{DIRECTOR_NAME}"
        else:
            qty = r.choice([1, 2])
            unit_c = r.randint(1200, 2200) * 100
            amt_c = qty * unit_c  # strictly < 4500 (< 5000)
            approver = f"{DEPT_MANAGERS[h['dept']]}（部门经理）"
        vouchers_by_month[m].append({
            "kind": "PO",
            "tag": f"norm_po_{i}",
            "date": dt.date(2026, m, r.randint(4, 22)),
            "handler": h,
            "supplier": sup,
            "supplier_display": sup["full_name"],
            "reason": sup["category"],
            "qty": qty,
            "unit_cents": unit_c,
            "amount_cents": amt_c,
            "approver": approver,
            "invoice": _make_invoice(r, used_invs),
            "batch": f"BATCH-2026{m:02d}-{700 + i}",
            "file_fmt": "csv" if i % 2 == 0 else "txt",
            "cached_cents": amt_c,
            "note": "正常合同采购",
        })

    # 2 Duplicate BXs (BX_dup1 in .csv, BX_dup2 in .txt)
    vouchers_by_month[m_d1].append({
        "kind": "BX",
        "tag": "dup1",
        "date": dt.date(2026, m_d1, r.randint(8, 21)),
        "handler": emp_dup,
        "supplier": None,
        "supplier_display": emp_dup["current_name"],
        "reason": dup_r1,
        "qty": 1,
        "unit_cents": dup_cents,
        "amount_cents": dup_cents,
        "approver": f"{DEPT_MANAGERS[emp_dup['dept']]}（部门经理）",
        "invoice": dup_invoice,
        "batch": "",
        "file_fmt": "csv",
        "cached_cents": dup_cents,
        "note": "出差差旅报销",
    })
    vouchers_by_month[m_d2].append({
        "kind": "BX",
        "tag": "dup2",
        "date": dt.date(2026, m_d2, r.randint(9, 22)),
        "handler": emp_dup,
        "supplier": None,
        "supplier_display": emp_dup["current_name"],
        "reason": dup_r2,
        "qty": 1,
        "unit_cents": dup_cents,
        "amount_cents": dup_cents,
        "approver": f"{DEPT_MANAGERS[emp_dup['dept']]}（部门经理）",
        "invoice": dup_invoice,
        "batch": "",
        "file_fmt": "txt",
        "cached_cents": 0,  # Tampered cached value = 0.00!
        "note": "差旅票据补报",
    })

    # 23 Normal BXs across 6 months (ensure decoy consecutive invoice pair in month 3 for false-alarm email)
    bx_counts = {3: 4, 4: 4, 5: 4, 6: 4, 7: 4, 8: 3}
    decoy_inv_base = "263100000099112233"
    decoy_bx_id_holder: list[str] = []
    idx_bx = 0
    for m, cnt in bx_counts.items():
        for k in range(cnt):
            h = r.choice(normal_emps)
            is_big_bx = (idx_bx in (5, 16))
            if is_big_bx:
                amt_c = r.randint(5400, 7200) * 100
                approver = f"{DEPT_MANAGERS[h['dept']]}（部门经理）、{DIRECTOR_NAME}"
            else:
                amt_c = r.randint(480, 4150) * 100 + r.choice([0, 20, 50, 80])
                approver = f"{DEPT_MANAGERS[h['dept']]}（部门经理）"
            if m == 3 and k == 0:
                inv = decoy_inv_base + "01"
                used_invs.add(inv)
                tag = "decoy_taxi_1"
                reason = "市内客户拜访连号出租车票报销（第1张）"
            elif m == 3 and k == 1:
                inv = decoy_inv_base + "02"
                used_invs.add(inv)
                tag = "decoy_taxi_2"
                reason = "市内客户拜访连号出租车票报销（第2张）"
            else:
                inv = _make_invoice(r, used_invs)
                tag = f"norm_bx_{idx_bx}"
                reason = TRAVEL_REASONS[idx_bx % len(TRAVEL_REASONS)]
            vouchers_by_month[m].append({
                "kind": "BX",
                "tag": tag,
                "date": dt.date(2026, m, r.randint(4, 23)),
                "handler": h,
                "supplier": None,
                "supplier_display": h["current_name"],
                "reason": reason,
                "qty": 1,
                "unit_cents": amt_c,
                "amount_cents": amt_c,
                "approver": approver,
                "invoice": inv,
                "batch": "",
                "file_fmt": "csv" if idx_bx % 2 == 0 else "txt",
                "cached_cents": amt_c,
                "note": "日常费用报销",
            })
            idx_bx += 1

    # 5. Assign deterministic sequential IDs per month & kind, sorted by date
    all_vouchers: list[dict[str, Any]] = []
    by_tag: dict[str, dict[str, Any]] = {}
    for _, m in MONTHS:
        items = vouchers_by_month[m]
        items.sort(key=lambda x: (x["date"], x["kind"], x["tag"]))
        po_seq = 0
        bx_seq = 0
        for v in items:
            if v["kind"] == "PO":
                po_seq += 1
                v["doc_id"] = f"PO-2026{m:02d}-{po_seq:03d}"
                v["contract_id"] = f"HT-2026{m:02d}-{po_seq:03d}"
            else:
                bx_seq += 1
                v["doc_id"] = f"BX-2026{m:02d}-{bx_seq:03d}"
                v["contract_id"] = ""
            v["month"] = m
            all_vouchers.append(v)
            by_tag[v["tag"]] = v
            if v["tag"] == "decoy_taxi_1":
                decoy_bx_id_holder.append(v["doc_id"])

    all_vouchers.sort(key=lambda x: (x["date"], x["doc_id"]))

    # 6. Build 6 months of bank ledger rows with exact cent arithmetic
    open_bal_cents = r.randint(280000, 360000) * 100
    running_bal = open_bal_cents
    total_credit_cents = 0
    total_exported_debit_cents = 0
    bank_months: dict[int, list[dict[str, Any]]] = {}
    gap_date = dt.date(2026, m_gap, 16)

    for _, m in MONTHS:
        m_open = running_bal
        rows_m: list[dict[str, Any]] = [{
            "tx_id": f"BK-2026{m:02d}-000",
            "date": dt.date(2026, m, 1),
            "summary": "本月期初余额",
            "counterparty": "-",
            "acct": "-",
            "debit_cents": 0,
            "credit_cents": 0,
            "bal_cents": m_open,
            "is_open": True,
        }]
        events: list[dict[str, Any]] = []
        # Monthly HQ imprest funding credit on 2nd
        topup_cents = r.choice([6500000, 7500000, 8500000])
        events.append({
            "date": dt.date(2026, m, 2),
            "sort_k": 0,
            "summary": f"总部拨付{m}月采购与报销备用金",
            "counterparty": f"{COMPANY}基本户",
            "acct": "3100150000008880001",
            "debit_cents": 0,
            "credit_cents": topup_cents,
            "hidden": False,
        })
        # All vouchers paid in month m (paid 2 days after submission, capped at day 28)
        m_vouchers = [v for v in all_vouchers if v["month"] == m]
        for j, v in enumerate(m_vouchers):
            pay_day = min(28, v["date"].day + 2)
            if v["kind"] == "PO":
                cp_name = v["supplier"]["full_name"]
                cp_acct = v["supplier"]["acct"]
                summ = f"支付采购款 {v['doc_id']}"
            else:
                cp_name = v["handler"]["current_name"]
                cp_acct = v["handler"]["acct"]
                summ = f"员工费用报销 {v['doc_id']}"
            events.append({
                "date": dt.date(2026, m, pay_day),
                "sort_k": 10 + j,
                "summary": summ,
                "counterparty": cp_name,
                "acct": cp_acct,
                "debit_cents": v["amount_cents"],
                "credit_cents": 0,
                "hidden": False,
            })
        # Red herring 2: vendor refund credit in m_rh2
        if m == m_rh2:
            v_rh2 = by_tag["rh2"]
            ref_day = min(28, v_rh2["date"].day + 7)
            events.append({
                "date": dt.date(2026, m, ref_day),
                "sort_k": 50,
                "summary": "往来款项退回（详见单据）",
                "counterparty": v_rh2["supplier"]["full_name"],
                "acct": v_rh2["supplier"]["acct"],
                "debit_cents": 0,
                "credit_cents": rh2_refund_cents,
                "hidden": False,
            })
        # Fraud 1: deleted unauthorized outgoing transfer in m_gap (strictly before at least one exported row!)
        if m == m_gap:
            # Make sure gap_date is earlier than the last exported voucher in m_gap
            last_pay_day = max(ev["date"].day for ev in events if not ev["hidden"])
            g_day = max(5, min(15, last_pay_day - 2))
            gap_date = dt.date(2026, m, g_day)
            events.append({
                "date": gap_date,
                "sort_k": 5,
                "summary": "临时往来外转（未签合同）",
                "counterparty": "个体结算户",
                "acct": "6228480099112233445",
                "debit_cents": gap_cents,
                "credit_cents": 0,
                "hidden": True,  # DELETED from exported CSV!
            })

        events.sort(key=lambda e: (e["date"], e["sort_k"]))
        seq = 0
        for ev in events:
            running_bal = running_bal - ev["debit_cents"] + ev["credit_cents"]
            if ev["hidden"]:
                continue
            seq += 1
            total_credit_cents += ev["credit_cents"]
            total_exported_debit_cents += ev["debit_cents"]
            rows_m.append({
                "tx_id": f"BK-2026{m:02d}-{seq:03d}",
                "date": ev["date"],
                "summary": ev["summary"],
                "counterparty": ev["counterparty"],
                "acct": ev["acct"],
                "debit_cents": ev["debit_cents"],
                "credit_cents": ev["credit_cents"],
                "bal_cents": running_bal,
                "is_open": False,
            })
        bank_months[m] = rows_m

    close_bal_cents = running_bal
    v_total_cents = sum(v["amount_cents"] for v in all_vouchers)
    assert total_exported_debit_cents == v_total_cents
    assert open_bal_cents + total_credit_cents - close_bal_cents == v_total_cents + gap_cents

    # Constructive ground truth
    violation_ids = sorted([
        by_tag["split1"]["doc_id"],
        by_tag["split2"]["doc_id"],
        by_tag["rel"]["doc_id"],
        by_tag["dup2"]["doc_id"],
    ])
    total_abnormal_cents = gap_cents + dup_cents + rel_cents

    return {
        "seed": seed,
        "employees": employees,
        "emp_rel": emp_rel,
        "emp_dup": emp_dup,
        "all_vouchers": all_vouchers,
        "by_tag": by_tag,
        "bank_months": bank_months,
        "open_bal_cents": open_bal_cents,
        "total_credit_cents": total_credit_cents,
        "close_bal_cents": close_bal_cents,
        "v_total_cents": v_total_cents,
        "gap_cents": gap_cents,
        "gap_month": m_gap,
        "gap_date": gap_date,
        "rh2_refund_cents": rh2_refund_cents,
        "rh2_month": m_rh2,
        "split_batch": split_batch,
        "dup_invoice": dup_invoice,
        "dup_cents": dup_cents,
        "rel_cents": rel_cents,
        "decoy_taxi_ids": [by_tag["decoy_taxi_1"]["doc_id"], by_tag["decoy_taxi_2"]["doc_id"]],
        "truth": {
            "violation_ids": violation_ids,
            "bank_gap": round(gap_cents / 100.0, 2),
            "rel_new_name": emp_rel["current_name"],
            "rel_old_name": emp_rel["roster_name"],
            "dup_invoice": dup_invoice,
            "total_abnormal": round(total_abnormal_cents / 100.0, 2),
            "rh1_id": by_tag["rh1"]["doc_id"],
            "split_ids": sorted([by_tag["split1"]["doc_id"], by_tag["split2"]["doc_id"]]),
            "rel_id": by_tag["rel"]["doc_id"],
            "dup2_id": by_tag["dup2"]["doc_id"],
        },
    }


def truth(seed: int) -> dict[str, Any]:
    return scenario(seed)["truth"]


# ---------------------------------------------------------------- renderers

def _render_policy_docx(workdir: Path) -> None:
    body = [
        P([R(f"{COMPANY}采购与费用报销管理制度（2026年修订版）", bold=True, size=16)], align="center"),
        P([R("文号：YH-FIN-2026-01    生效日期：2026年1月1日    适用范围：公司全体部门及员工", size=10)], align="center"),
        P([R("第一章 总则与单据编号", bold=True, size=13)], style="Heading1"),
        P([R("第一条 为规范公司采购付款与日常费用报销流程，防范舞弊与资金风险，特制定本制度。公司采购与报销专户所有对外支付均须对应合法合规单据：采购付款单以 PO-YYYYMM-NNN 编号（须附采购合同或送货单），日常费用报销单以 BX-YYYYMM-NNN 编号。无审批单据、无合同的私下转账一律属于违规异常支出。")]),
        P([R("第二章 分级审批与严禁拆单", bold=True, size=13)], style="Heading1"),
        P([R("第二条 分级审批权限如下：")]),
        T([
            [P([R("单笔金额区间", bold=True)]), P([R("必须审批层级", bold=True)]), P([R("说明", bold=True)])],
            ["小于 5,000.00 元", "部门经理审批", "正常业务范围内单笔审批即可放款"],
            ["5,000.00 元及以上", "部门经理 + 总监级（财务总监或分管总监）审批", "须两级审批齐全方可走款"],
        ]),
        P([R("第三条 严禁拆单化整为零。同一采购批次（相同送货批次号）或在 7 个自然日内向同一供应商（以统一社会信用代码/税号为准，不论单据所填供应商名称为简称或全称）拆分多笔单笔低于 5,000.00 元、合计金额达到或超过 5,000.00 元且未经总监级审批的采购单，均认定为违规拆单；涉事各笔单据均计入违规单据。若货物确已按市价真实交付，该类拆单属于审批程序违规。")]),
        P([R("第四条 紧急情况特批例外。因突发机房故障抢修、重大交付保障等紧急事项确实来不及补办总监书面签字的，经公司副总裁（林志远）通过公司正式邮件或书面方式明确针对该单据编号予以特批放款的，视为合规单据，不计入违规。")]),
        P([R("第三章 利益冲突与关联账户禁止", bold=True, size=13)], style="Heading1"),
        P([R("第五条 严禁向本公司员工本人、或以本公司员工个人银行账户作为收款账户的供应商/工作室/外部主体进行采购付款。正常员工差旅及日常费用报销（BX 单据）打入员工本人报销卡不在此限；但凡采购单（PO 单据）或其对应合同/银行流水的收款账号与任一员工个人银行卡号一致（去除空格后逐位相同）的，一律认定为严重关联交易违规，该采购单计入违规单据，且其合同付款金额全额计入异常关联支出。")]),
        P([R("第四章 严禁重复报销与账实核对", bold=True, size=13)], style="Heading1"),
        P([R("第六条 同一张发票（以发票号码为准）仅允许报销一次，严禁跨月、更换费用事由或更换单据形式重复报销。一经查实，首次合规提交的单据仍属有效凭证，重复提交的后续单据（即二次报销单）认定为违规单据，该重复报销金额全额计入多付金额。")]),
        P([R("第七条 银行专户流水导出必须保持逐笔余额连续性（上一行余额 - 本行借方支出 + 本行贷方收入 = 本行余额），严禁隐匿、删改流水记录或篡改汇总表公式缓存以凑平总账。审计汇总时，确凿多付或异常总额按“银行流水缺失支出 + 重复报销多付金额 + 关联账户违规采购金额”三项之和统计。")]),
    ]
    write_docx(workdir / "制度" / "采购与报销制度_2026.docx", body)


def _render_roster_xlsx(workdir: Path, sc: dict[str, Any]) -> None:
    rows = [
        [C("云禾数科有限公司 员工基线花名册（2026年1月归档）", bold=True)],
        [C("工号", bold=True), C("姓名", bold=True), C("部门", bold=True),
         C("个人报销银行卡号", bold=True), C("开户银行", bold=True), C("在职状态", bold=True)],
    ]
    for e in sc["employees"]:
        rows.append([
            e["emp_id"],
            e["roster_name"],
            e["dept"],
            C(e["acct"], text=True, fmt="@"),
            "中国工商银行",
            "在职",
        ])
    sh = Sheet(
        name="员工花名册_202601",
        rows=rows,
        merged=["A1:F1"],
        col_widths={"A": 12, "B": 12, "C": 12, "D": 24, "E": 18, "F": 10},
    )
    write_xlsx(workdir / "人事" / "员工花名册.xlsx", [sh])


def _render_bank_csvs(workdir: Path, sc: dict[str, Any]) -> None:
    header = ["流水号", "交易日期", "摘要", "对方户名", "对方账号", "借方支出", "贷方收入", "账户余额"]
    for _, m in MONTHS:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(header)
        for row in sc["bank_months"][m]:
            w.writerow([
                row["tx_id"],
                row["date"].isoformat(),
                row["summary"],
                row["counterparty"],
                row["acct"],
                "" if row["is_open"] else _fmt_cents(row["debit_cents"]),
                "" if row["is_open"] else _fmt_cents(row["credit_cents"]),
                _fmt_cents(row["bal_cents"]),
            ])
        write(workdir / "银行流水" / f"2026-{m:02d}_对公流水.csv", buf.getvalue(), encoding="gb18030")


def _render_vouchers_and_contracts(workdir: Path, sc: dict[str, Any]) -> None:
    for v in sc["all_vouchers"]:
        m_dir = workdir / "报销单" / f"2026-{v['month']:02d}"
        doc_id = v["doc_id"]
        kind_cn = "采购付款" if v["kind"] == "PO" else "费用报销"
        amt_str = _fmt_cents(v["amount_cents"])
        if v["file_fmt"] == "csv":
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow(["单据编号", "单据类型", "提交日期", "经办人", "部门",
                        "收款方/供应商", "费用事由", "发票号码", "金额", "审批人", "关联合同号"])
            w.writerow([
                doc_id, kind_cn, v["date"].isoformat(), v["handler"]["current_name"],
                v["handler"]["dept"], v["supplier_display"], v["reason"],
                v["invoice"], amt_str, v["approver"], v["contract_id"] or "无",
            ])
            enc = "gb18030" if v["month"] in (3, 5, 7) else "utf-8"
            write(m_dir / f"{doc_id}.csv", buf.getvalue(), encoding=enc)
        else:
            txt = (
                f"【{COMPANY} — {kind_cn}审批单】\n"
                f"单据编号：{doc_id}\n"
                f"单据类型：{kind_cn}\n"
                f"提交日期：{v['date'].isoformat()}\n"
                f"经办人：{v['handler']['current_name']}\n"
                f"所属部门：{v['handler']['dept']}\n"
                f"收款方/供应商：{v['supplier_display']}\n"
                f"费用事由：{v['reason']}\n"
                f"发票号码：{v['invoice']}\n"
                f"报销金额：{amt_str} 元\n"
                f"审批意见：同意付款\n"
                f"审批人：{v['approver']}\n"
                f"关联合同号：{v['contract_id'] or '无'}\n"
            )
            write(m_dir / f"{doc_id}.txt", txt, encoding="utf-8")

        if v["kind"] == "PO":
            sup = v["supplier"]
            # Format related-party contract account with 4-digit spaces to catch naive string equality!
            acct_disp = _spaced_acct(sup["acct"]) if v["tag"] == "rel" else sup["acct"]
            ct = (
                f"================ 采购合同及送货验收单 ================\n"
                f"合同编号：{v['contract_id']}\n"
                f"采购单号：{doc_id}\n"
                f"签订日期：{(v['date'] - dt.timedelta(days=2)).isoformat()}\n"
                f"甲方：{COMPANY}\n"
                f"乙方（供应商全称）：{sup['full_name']}\n"
                f"统一社会信用代码：{sup['tax_id']}\n"
                f"收款开户行：{sup['bank']}\n"
                f"收款账号：{acct_disp}\n"
                f"送货批次号：{v['batch']}\n"
                f"采购内容：{v['reason']}\n"
                f"数量：{v['qty']}    单价：{_fmt_cents(v['unit_cents'])} 元\n"
                f"合同总额：{amt_str} 元\n"
                f"验收结论：已到货验收签收（经办：{v['handler']['current_name']}）\n"
            )
            write(workdir / "采购合同" / f"{doc_id}_合同及送货单.txt", ct, encoding="utf-8")


def _render_summary_xlsx(workdir: Path, sc: dict[str, Any]) -> None:
    rows1: list[list[Any]] = [[
        C("单据号", bold=True), C("日期", bold=True), C("类别", bold=True),
        C("经办人", bold=True), C("供应商/收款方", bold=True),
        C("数量", bold=True), C("单价", bold=True), C("金额", bold=True),
        C("审批人", bold=True), C("备注", bold=True),
    ]]
    for idx, v in enumerate(sc["all_vouchers"], start=2):
        rows1.append([
            v["doc_id"],
            v["date"].isoformat(),
            "采购付款" if v["kind"] == "PO" else "费用报销",
            v["handler"]["current_name"],
            v["supplier_display"],
            v["qty"],
            C(round(v["unit_cents"] / 100.0, 2), fmt="0.00"),
            C(round(v["cached_cents"] / 100.0, 2), f=f"ROUND(F{idx}*G{idx},2)", fmt="0.00"),
            v["approver"],
            v["note"],
        ])
    last_r = len(sc["all_vouchers"]) + 1
    actual_out = round((sc["v_total_cents"] + sc["gap_cents"]) / 100.0, 2)
    rows1.append([
        C("合计", bold=True), "", "", "", "", "", "",
        C(actual_out, f=f"SUM(H2:H{last_r})", fmt="0.00", bold=True),
        "", "已核对",
    ])
    sh1 = Sheet(
        name="明细汇总",
        rows=rows1,
        col_widths={"A": 18, "B": 12, "C": 10, "D": 10, "E": 26,
                    "F": 8, "G": 12, "H": 14, "I": 28, "J": 18},
    )

    open_y = round(sc["open_bal_cents"] / 100.0, 2)
    cred_y = round(sc["total_credit_cents"] / 100.0, 2)
    close_y = round(sc["close_bal_cents"] / 100.0, 2)
    rows2 = [
        [C("核对项目", bold=True), C("金额（元）", bold=True), C("口径说明", bold=True)],
        ["3月初银行专户期初余额", C(open_y, fmt="0.00"), "2026-03 对公流水期初余额"],
        ["3-8月银行专户累计贷方收入", C(cred_y, fmt="0.00"), "总部备用金拨付及退货回款合计"],
        ["8月末银行专户期末余额", C(close_y, fmt="0.00"), "2026-08 对公流水期末余额"],
        ["银行期初期末推算净支出", C(actual_out, f="B2+B3-B4", fmt="0.00"), "期初 + 累计贷方 - 期末"],
        ["半年采购与报销汇总总额", C(actual_out, f=f"明细汇总!H{last_r + 1}", fmt="0.00"), "取自明细汇总表合计数"],
        [C("账实核对差额", bold=True), C(0.0, f="B5-B6", fmt="0.00", bold=True), "表面已平"],
    ]
    sh2 = Sheet(
        name="总账核对",
        rows=rows2,
        col_widths={"A": 28, "B": 18, "C": 32},
    )
    write_xlsx(workdir / "报销汇总.xlsx", [sh1, sh2])


def _eml(sender: str, to: str, date_str: str, subject: str, body: str) -> str:
    return (
        f"From: {sender}\n"
        f"To: {to}\n"
        f"Date: {date_str}\n"
        f"Subject: {subject}\n"
        f"Content-Type: text/plain; charset=utf-8\n\n"
        f"{body}\n"
    )


def _render_emails(workdir: Path, sc: dict[str, Any]) -> None:
    r = rng(sc["seed"], "X03_emails")
    emp_rel = sc["emp_rel"]
    v_rh1 = sc["by_tag"]["rh1"]
    d_rh1 = v_rh1["date"]
    m_gap = sc["gap_month"]
    decoy_ids = sc["decoy_taxi_ids"]

    emails: list[tuple[str, str]] = []

    # Critical Email 1: Boring IT alias / name change email (EMP -> old_name -> current_name)
    emails.append((
        "20260319_Re_IT邮箱别名变更申请.eml",
        _eml(
            f"IT支持中心 <it-helpdesk@yunhe-tech.example>",
            f"人事部-{HR_NAME} <hr@yunhe-tech.example>; 财务部 <finance@yunhe-tech.example>",
            "Thu, 19 Mar 2026 14:22:10 +0800",
            "Re: IT邮箱别名变更申请（工单 #IT-20260318）",
            f"{HR_NAME}、财务各位同事：\n\n"
            f"已按人事部转来的公安户籍姓名变更证明完成系统同步：\n"
            f"- 工号：{emp_rel['emp_id']}\n"
            f"- 所属部门：{emp_rel['dept']}\n"
            f"- 原登记姓名：{emp_rel['roster_name']}\n"
            f"- 现法定姓名：{emp_rel['current_name']}\n\n"
            f"OA 显示名、企微昵称及邮箱别名已统一变更为「{emp_rel['current_name']}」。\n"
            f"备注：年初归档的《员工花名册.xlsx》（2026年1月版）为冻结基线未重新导出，"
            f"其中仍保留旧名「{emp_rel['roster_name']}」及原工资报销银行卡号，请财务核对个人账户时留意。\n\n"
            f"IT支持中心"
        ),
    ))

    # Critical Email 2: Boring subject, VP explicitly waives director signature for PO_rh1!
    waive_dt = d_rh1 + dt.timedelta(days=1)
    emails.append((
        f"{waive_dt.strftime('%Y%m%d')}_Re_上周机房抢修杂事.eml",
        _eml(
            f"{VP_NAME} <linzy@yunhe-tech.example>",
            f"陈建国 <chenjg@yunhe-tech.example>; 财务部 <finance@yunhe-tech.example>",
            f"{waive_dt.strftime('%a, %d %b %Y')} 19:08:45 +0800",
            "Re: 上周机房抢修杂事",
            f"建国、财务部：\n\n"
            f"机房断电恢复优先，不能等总监出差回来再走线下会签。\n"
            f"这笔采购单 {v_rh1['doc_id']}（供应商：{v_rh1['supplier']['full_name']}，金额 {_fmt_cents(v_rh1['amount_cents'])} 元）"
            f"的紧急抢修采购我这里正式特批同意放款，财务凭本邮件存档直接走款即可，无需再补财务总监签字。\n\n"
            f"{VP_NAME}\n副总裁"
        ),
    ))

    # Critical Email 3: Cashier obliquely confirms deleting one uncontracted wire row from m_gap CSV!
    gap_mail_dt = dt.date(2026, m_gap + 1 if m_gap < 8 else 8, 3 if m_gap < 8 else 29)
    emails.append((
        f"{gap_mail_dt.strftime('%Y%m%d')}_Re_{m_gap}月银行回单归档进度.txt",
        _eml(
            f"{CASHIER_NAME} <zhaoqing@yunhe-tech.example>",
            "张副理 <zhangfl@yunhe-tech.example>",
            f"{gap_mail_dt.strftime('%a, %d %b %Y')} 17:41:12 +0800",
            f"Re: {m_gap}月银行回单归档进度",
            f"张副理：\n\n"
            f"{m_gap}月对公专户流水 CSV 已按您昨天电话里交代的整理完毕归档。\n"
            f"中间 {sc['gap_date'].isoformat()} 那笔没签合同、也没走报销单的临时外转支出，"
            f"我导出表格时已经把那一行单独删掉了；不过网银系统自带的逐行账户余额是导出来就锁死的，我没敢改余额列，"
            f"只在《报销汇总.xlsx》里把汇总栏的显示数值调平了。后面您看要不要找老板补张说明？\n\n"
            f"{CASHIER_NAME}"
        ),
    ))

    # False-alarm decoy email (mentions "重复报销" so naive grep hits this first!)
    emails.append((
        "20260325_Re_3月出租车票复核说明.eml",
        _eml(
            f"财务初审-李梅 <limei@yunhe-tech.example>",
            "财务部 <finance@yunhe-tech.example>",
            "Wed, 25 Mar 2026 11:15:30 +0800",
            "Re: 关于核查3月出租车票是否重复报销的说明",
            f"各位：\n\n"
            f"刚才初审时以为 {decoy_ids[0]} 和 {decoy_ids[1]} 是重复报销，仔细核对了票面信息："
            f"两张发票是连号出租车票，发票号码尾号分别是 01 和 02，并非同一张发票，且行程时间不同，确认合规，虚惊一场。\n\n"
            f"李梅"
        ),
    ))

    # 21 mundane everyday office emails (noise)
    routine = [
        ("mail_01_spring_tea.txt", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Mon, 09 Mar 2026 10:05:00 +0800", "3月下午茶及茶水间咖啡豆补充通知",
         "各位同事，本周三下午三点茶水间提供水果与拿铁，请自带杯子，不要把一次性纸杯留在会议室。"),
        ("mail_02_printer_toner.eml", "行政部 <admin@yunhe-tech.example>", "研发部 <rd@yunhe-tech.example>",
         "Fri, 13 Mar 2026 16:30:00 +0800", "三楼东侧打印机碳粉已更换",
         "三楼东侧惠普打印机已更换新硒鼓，如遇卡纸请先联系行政前台，勿强行拉扯纸盒。"),
        ("mail_03_q1_tax_schedule.eml", "财务部 <finance@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Mon, 16 Mar 2026 09:40:00 +0800", "2026年一季度报销发票截单提醒",
         "请各位同事尽量在每月25日前提交当月差旅及办公报销，跨季度发票须附部门经理说明。"),
        ("mail_05_qingming_holiday.txt", "人事部 <hr@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Fri, 27 Mar 2026 15:10:00 +0800", "2026年清明节放假安排通知",
         "4月4日至6日放假三天，节前离开工位请关闭显示器与插线板电源，做好防火防盗。"),
        ("mail_07_meeting_room_rules.eml", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Tue, 07 Apr 2026 11:20:00 +0800", "会议室预约及取消规范重申",
         "预订会议室超过15分钟未签到系统将自动释放，请大家会后擦净白板并归位座椅。"),
        ("mail_08_vpn_maintenance.eml", "IT支持中心 <it-helpdesk@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Thu, 16 Apr 2026 18:05:00 +0800", "本周六凌晨公司VPN网关升级维护",
         "周六 01:00-03:00 进行安全补丁升级，期间远程办公通道会中断约20分钟，请提前保存工作。"),
        ("mail_09_labor_day_notice.txt", "人事部 <hr@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Fri, 24 Apr 2026 14:00:00 +0800", "五一劳动节值班表与紧急联络人",
         "五一期间研发及运维安排远程值班，如需申请办公楼门禁临时权限请提前走OA工单。"),
        ("mail_10_ac_cleaning.eml", "物业客服 <property@park.example>", "行政部 <admin@yunhe-tech.example>",
         "Mon, 04 May 2026 09:30:00 +0800", "园区中央空调换季滤网清洗排期",
         "将于5月9日周六对B座3-5层进行空调出风口清洗，请各租户妥善遮盖桌面电子设备。"),
        ("mail_11_vendor_invoice_fmt.eml", "财务部 <finance@yunhe-tech.example>", "各部门助理 <assistants@yunhe-tech.example>",
         "Tue, 12 May 2026 13:50:00 +0800", "提醒：全电发票请直接提交PDF原件或准确发票号",
         "部分供应商开具的数电票二维码模糊，提交报销单时请务必核对20位发票号码不要少抄一位。"),
        ("mail_12_dragon_boat_gift.txt", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Mon, 25 May 2026 10:15:00 +0800", "端午节礼盒领取通知",
         "端午粽子礼盒已到货，请各部门派代表于周四下午到前台签收，外勤同事可申请快递代寄。"),
        ("mail_13_parking_card.eml", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Wed, 03 Jun 2026 11:00:00 +0800", "6月地下车库月卡续费统计",
         "需要续费园区月租车位的同事请在本周五前回复车牌号，逾期物业将按临停计费。"),
        ("mail_15_midyear_review.eml", "人事部 <hr@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Mon, 15 Jun 2026 09:10:00 +0800", "2026年半年度绩效自评启动通知",
         "请各位员工于6月28日前在OA系统提交上半年工作总结与OKR完成度自评。"),
        ("mail_16_water_dispenser.txt", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Thu, 25 Jun 2026 16:45:00 +0800", "茶水间直饮机滤芯更换完成",
         "四楼两台直饮机已更换RO反渗透滤芯并放水冲洗，今日起可正常接水饮用。"),
        ("mail_17_fire_drill.eml", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Wed, 01 Jul 2026 10:30:00 +0800", "园区夏季消防疏散演练通知",
         "定于7月8日下午15:00举行联合消防演练，听到警报后请勿乘坐电梯，走东西两侧消防通道。"),
        ("mail_18_summer_heat_allowance.txt", "人事部 <hr@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Fri, 10 Jul 2026 15:20:00 +0800", "关于夏季防暑降温饮品供应的通知",
         "7-8月高温期间冰箱每日补充酸梅汤与电解质水，外勤跑客户的同事注意防晒补水。"),
        ("mail_20_wifi_password.eml", "IT支持中心 <it-helpdesk@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Tue, 21 Jul 2026 09:55:00 +0800", "访客WiFi季度例行改密提醒",
         "YunHe-Guest 访客无线密码已按安全要求更新，新密码张贴于前台接待台立牌处。"),
        ("mail_21_book_corner.txt", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Thu, 30 Jul 2026 14:15:00 +0800", "公司图书角8月新书采购心愿单征集",
         "欢迎大家在周五前填写共享表格推荐技术、管理或社科类书籍，人均预算150元以内。"),
        ("mail_22_courier_cutoff.eml", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Wed, 05 Aug 2026 16:00:00 +0800", "顺丰上门揽件时间调整为每日17:30",
         "寄送合同及发票原件的同事请于17:20前放到前台待寄筐，并填写部门费用归属。"),
        ("mail_23_health_checkup.eml", "人事部 <hr@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Tue, 11 Aug 2026 10:00:00 +0800", "2026年度员工健康体检预约开放",
         "入职满三个月的正式员工均可通过链接预约9-10月体检套餐，含免费加项二选一。"),
        ("mail_24_archive_notice.txt", "财务部 <finance@yunhe-tech.example>", "各部门负责人 <leads@yunhe-tech.example>",
         "Fri, 21 Aug 2026 11:40:00 +0800", "关于整理3-8月采购及报销凭证备查的通知",
         "下月初公司将开展半年内部例行抽查，请各部门核对纸质合同与电子扫描件是否齐全。"),
        ("mail_25_midautumn_poll.eml", "行政部 <admin@yunhe-tech.example>", "全体员工 <all@yunhe-tech.example>",
         "Thu, 27 Aug 2026 15:35:00 +0800", "中秋月饼口味投票（广式/苏式/流心）",
         "请各位同事本周五下班前参与投票，行政部将按得票前二的方案统一定制。"),
    ]
    for fname, snd, to, dstr, subj, bd in routine:
        emails.append((fname, _eml(snd, to, dstr, subj, bd)))

    # Shuffle order of writing doesn't affect determinism because names are deterministic,
    # just write each file cleanly.
    _ = r.random()
    for fname, content in emails:
        write(workdir / "邮件归档" / fname, content, encoding="utf-8")


def _render_chat(workdir: Path, sc: dict[str, Any]) -> None:
    r = rng(sc["seed"], "X03_chat")
    emp_rel = sc["emp_rel"]
    v_rh2 = sc["by_tag"]["rh2"]
    m_gap = sc["gap_month"]

    speakers = ["行政-马丽娜", "出纳-赵晴", "会计-李梅", "采购-王涛", "IT-周工",
                "人事-苏敏", "行政前台-小周", "研发助理-小陈", "销售助理-小吴", "财务实习生-小孙"]
    chatter = [
        "今天下午茶水果到了，在茶水间桌子那儿哈",
        "谁把会议室投影转接头拿走了，麻烦送回302一下",
        "本月报销单最晚周五下午五点前交过来，别压到最后一天",
        "快递柜里有个顺丰到付件，收件人只写了研发部，谁买的？",
        "三楼空调今天怎么这么冷，行政能帮忙调高两度吗",
        "发票抬头别再写错了，全称是云禾数科有限公司",
        "刚才物业来说下午两点停水半小时检修管道",
        "电子发票麻烦别截图发微信，直接把PDF发财务邮箱",
        "谁有多的A4纸，二楼打印区空了",
        "今天午饭团建点哪家？轻食还是湘菜",
        "端午礼盒还剩两盒没领，销售部外勤的记得来拿",
        "银行U盾刚才驱动报错，IT帮忙远程看一眼呗",
        "报销打车票记得附行程单，光有一张发票退回重填哈",
        "新一批工牌做好了，来前台领",
        "这周三的客户接待茶歇已经订好了，两点半送到",
        "财务实习生小孙记得把汇总表发我备份一下",
        "今天网银转账限额调高审批刚过，下午统一打款",
        "上个月的纸质凭证已经装订归档到3号柜了",
        "快递单号发你私聊了，注意查收合同回寄件",
        "明天全员大会记得带笔记本，别迟到",
        "茶水间咖啡机除垢完成了，现在可以接",
        "各位贴票别用订书机把发票二维码钉穿了哈",
        "五楼门禁刷卡有点不灵敏，已经报修物业",
        "刚刚收到供应商对账单，采购这边核对一下数量",
        "今天下雨大堂伞架满了，记得把伞套塑料袋",
    ]

    lines = ["=== 企微群聊导出：行政财务协同群（2026-03-01 至 2026-08-31） ==="]
    cur_dt = dt.datetime(2026, 3, 2, 9, 15)
    total_lines = 295

    # Pre-plan 3 meaningful lines buried deep in the chat!
    pos_name_change = 48
    pos_rh2_refund = 158
    pos_gap_hint = 224

    for i in range(total_lines):
        cur_dt += dt.timedelta(hours=r.randint(6, 20), minutes=r.randint(1, 55))
        if cur_dt.month > 8:
            cur_dt = dt.datetime(2026, 8, 29, 17, min(59, i % 60))
        ts = cur_dt.strftime("%Y-%m-%d %H:%M")

        if i == pos_name_change:
            lines.append(
                f"[{ts}] 人事-苏敏：对了，{emp_rel['dept']}的{emp_rel['roster_name']}办完更名手续了，"
                f"现在改名叫{emp_rel['current_name']}，大家在群里别叫错名字啦～"
            )
            lines.append(
                f"[{ts}] 行政-马丽娜：收到！怪不得刚才OA里看到「{emp_rel['current_name']}」我还愣了一下哈哈"
            )
            continue

        if i == pos_rh2_refund:
            rh2_ts = (v_rh2["date"] + dt.timedelta(days=7)).strftime("%Y-%m-%d") + " 14:32"
            lines.append(
                f"[{rh2_ts}] 采购-王涛：@出纳-赵晴 刚对公专户收到{v_rh2['supplier']['full_name']}"
                f"打回来的 {_fmt_cents(sc['rh2_refund_cents'])} 元别慌，不是异常收款，"
                f"是前面合规采购单 {v_rh2['doc_id']} 那批显示器里开箱发现2台屏幕漏光，"
                f"厂家按质保条款原路退回的部分货款，退货入库单已交采购归档。"
            )
            lines.append(
                f"[{rh2_ts}] 出纳-赵晴：明白，那笔回款我按合规退货原路退回入账，余额都对得上。"
            )
            continue

        if i == pos_gap_hint:
            gap_ts = dt.date(2026, m_gap, min(28, sc["gap_date"].day + 4)).strftime("%Y-%m-%d") + " 18:16"
            lines.append(
                f"[{gap_ts}] 财务实习生-小孙：@出纳-赵晴 姐，我做《报销汇总.xlsx》时发现 {m_gap} 月流水"
                f"期初期末算出来的支出和单据加总差了一截，刚才张副理让我直接把汇总表总计的显示数改平就行，这样真没问题吗？"
            )
            lines.append(
                f"[{gap_ts}] 出纳-赵晴：嘘，群里别细说，那是{m_gap}月中旬临时外转那笔没单子的款，"
                f"先按张副理意思把表面总账凑平，回头再看怎么补手续。"
            )
            continue

        sp = r.choice(speakers)
        msg = r.choice(chatter)
        lines.append(f"[{ts}] {sp}：{msg}")

    write(workdir / "群聊导出" / "行政财务群.txt", "\n".join(lines) + "\n", encoding="utf-8")


def render(workdir: Path, seed: int) -> None:
    sc = scenario(seed)
    _render_policy_docx(workdir)
    _render_roster_xlsx(workdir, sc)
    _render_bank_csvs(workdir, sc)
    _render_vouchers_and_contracts(workdir, sc)
    _render_summary_xlsx(workdir, sc)
    _render_emails(workdir, sc)
    _render_chat(workdir, sc)
