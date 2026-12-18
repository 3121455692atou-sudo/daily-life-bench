"""Generator and constructive ground truth for X05_blind_reconcile_nightmare.

Pure Python 3.10+ stdlib + lib/ + PIL.
100% deterministic for any given seed.
"""
from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write
from lib.docx import P, PageBreak, R, T, write_docx
from lib.xlsx import C, Sheet, write_xlsx

COMPANY = "星曜智联科技有限公司"
BANK_NAME = "华东商业银行"
BASIC_ACCT_TAIL = "4821"
BASIC_ACCT_FULL = "62148502190004821"
FX_ACCT_TAIL = "9037"
FX_ACCT_FULL = "62148502190009037"

FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
]

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}

DOMESTIC_CLIENTS = [
    "云帆数科有限公司",
    "启航工业软件有限公司",
    "青岚医疗信息有限公司",
    "辰光智慧物流有限公司",
    "博雅教育科技股份有限公司",
    "恒泰供应链管理有限公司",
    "景行智能制造有限公司",
    "天枢能源数据有限公司",
    "睿思金融信息技术有限公司",
    "锦程零售科技股份有限公司",
    "澜沧农业物联网有限公司",
    "明远智创科技有限公司",
    "瀚海跨境电商有限公司",
    "鼎信企业服务有限公司",
    "海川数据科技有限公司",
    "科瑞精密电子有限公司",
]

OVERSEAS_CLIENTS = [
    "Nordic Cloud AB",
    "Helios Systems GmbH",
    "Vespera Labs Pte. Ltd.",
    "Kestrel Data Inc.",
]

VENDORS = [
    "华信云算科技有限公司",
    "中安网络技术有限公司",
    "东岳办公物业管理有限公司",
    "智汇人才咨询有限公司",
    "捷讯数据存储有限公司",
    "瑞达企业法务事务所",
    "蓝鲸广告传媒有限公司",
    "百川软件分发有限公司",
    "宏图硬件集成有限公司",
    "优联专线通信有限公司",
    "致远财税审计事务所",
    "新锐设计工作室",
]

RENAME_VENDOR_PAIRS = [
    ("星海云动网络有限公司", "星海数智科技有限公司", "91310115MA1K88923X", "6228480019283746511"),
    ("光年算力网络有限公司", "光年智算科技有限公司", "91310115MA1K77419P", "6228480019285519023"),
    ("极光互联信息有限公司", "极光云智科技有限公司", "91310115MA1K63082M", "6228480019286640287"),
]

EMPLOYEES = ["林小满", "陈思远", "许嘉宁", "陆知行", "苏清禾", "赵凯", "周明远", "沈静雯", "许文静", "唐书瑶", "顾承安", "韩冬梅"]

ZIP_FIXED_TIME = (2026, 9, 30, 18, 0, 0)


def _find_font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    raise RuntimeError("No CJK font found on system")


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    fp = _find_font_path()
    key = (fp, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(fp, size)
    return _FONT_CACHE[key]


def _fmt_yuan(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def _fmt_yuan_plain(cents: int) -> str:
    return f"{cents / 100:.2f}"


@dataclass
class RevRow:
    rev_id: str
    date: str
    client: str
    contract_id: str
    qty: int
    unit_cents: int
    booked_cents: int          # true formula value E*F
    cached_cents: int          # stored XML cached value (differs on stale row)
    pay_status: str
    note: str
    kind: str                  # normal_paid, normal_ar, stale_paid, draft_void, deposit, vat_inc, fx
    bank_credit_cents: int     # RMB basic account inflow in Q3 (0 if AR or FX)
    bank_date: str | None
    extra: dict[str, Any]


@dataclass
class CostRow:
    cost_id: str
    date: str
    vendor: str
    ref_code: str
    qty: int
    unit_cents: int
    booked_cents: int          # true formula value E*F
    cached_cents: int          # stored XML cached value
    pay_status: str
    note: str
    kind: str                  # normal_paid, normal_ap, stale_paid, rebate_ap, dup_old, dup_new
    bank_debit_cents: int
    bank_date: str | None
    bank_acct: str
    extra: dict[str, Any]


@dataclass
class BankTx:
    date: str
    seq: str
    counterparty: str
    acct: str
    debit_cents: int
    credit_cents: int
    balance_cents: int
    summary: str
    deleted: bool = False


def build_scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "X05_scenario_v1")

    clients = list(DOMESTIC_CLIENTS)
    r.shuffle(clients)
    vendors = list(VENDORS)
    r.shuffle(vendors)

    fx_client = OVERSEAS_CLIENTS[r.randrange(len(OVERSEAS_CLIENTS))]
    dup_old_name, dup_new_name, dup_uscc, dup_acct = RENAME_VENDOR_PAIRS[r.randrange(len(RENAME_VENDOR_PAIRS))]
    petty_emp = r.choice(["赵凯", "陈思远", "陆知行"])
    ops_emp = r.choice(["顾承安", "周明远"])
    sales_emp = r.choice(["唐书瑶", "沈静雯"])
    proc_emp = r.choice(["韩冬梅", "苏清禾"])
    hr_emp = "许嘉宁"
    fin_lead = "许文静"

    # Assign distinct domestic clients
    c_normal_paid = clients[0:7]
    c_stale = clients[7]
    c_normal_ar = clients[8:11]
    c_draft_void = clients[11]
    c_deposit = clients[12]
    c_vat_inc = clients[13]
    c_deferred = clients[14]

    # Pick deterministic non-trivial amounts (in integer cents)
    # 1. Normal paid domestic (7 rows) - multiples of 5000 cents (50 yuan) so *1.06 is exact cents
    rev_specs: list[dict[str, Any]] = []
    dates_rev = [
        "2026-07-06", "2026-07-14", "2026-07-22", "2026-07-29",
        "2026-08-05", "2026-08-11", "2026-08-19", "2026-08-23",
        "2026-08-28", "2026-09-03", "2026-09-09", "2026-09-12",
        "2026-09-18", "2026-09-22", "2026-09-26",
    ]

    for idx, cname in enumerate(c_normal_paid):
        qty = r.randint(2, 6)
        unit_yuan = r.randrange(85, 220, 5) * 100  # e.g. 8500..21500
        unit_cents = unit_yuan * 100
        excl_cents = qty * unit_cents
        gross_cents = excl_cents * 106 // 100
        rev_specs.append({
            "client": cname, "qty": qty, "unit_cents": unit_cents,
            "booked_cents": excl_cents, "cached_cents": excl_cents,
            "pay_status": "已收款(基本户)", "note": "季度技术服务费（不含税）",
            "kind": "normal_paid", "bank_credit_cents": gross_cents, "extra": {},
        })

    # Stale cache revenue row (Trap 1b): qty bumped by 2, cached reflects old qty
    stale_rev_q_old = r.randint(6, 10)
    stale_rev_q_delta = r.randint(2, 3)
    stale_rev_q_true = stale_rev_q_old + stale_rev_q_delta
    stale_rev_unit = r.randrange(28, 46, 2) * 100 * 100  # 2800..4400 yuan in cents (multiple of 200 yuan)
    stale_rev_true = stale_rev_q_true * stale_rev_unit
    stale_rev_cached = stale_rev_q_old * stale_rev_unit
    stale_rev_diff = stale_rev_true - stale_rev_cached
    rev_specs.append({
        "client": c_stale, "qty": stale_rev_q_true, "unit_cents": stale_rev_unit,
        "booked_cents": stale_rev_true, "cached_cents": stale_rev_cached,
        "pay_status": "已收款(基本户)", "note": "年度运维订阅服务（按月计价，不含税）",
        "kind": "stale_paid", "bank_credit_cents": stale_rev_true * 106 // 100,
        "extra": {"q_old": stale_rev_q_old, "stale_diff": stale_rev_diff},
    })

    # 3 normal AR domestic contracts (accepted late Sept, payment due Oct)
    for cname in c_normal_ar:
        qty = r.randint(1, 4)
        unit_cents = r.randrange(120, 260, 5) * 100 * 100
        excl_cents = qty * unit_cents
        rev_specs.append({
            "client": cname, "qty": qty, "unit_cents": unit_cents,
            "booked_cents": excl_cents, "cached_cents": excl_cents,
            "pay_status": "应收未收(10月回款)", "note": "已验收开票，账期30天（不含税）",
            "kind": "normal_ar", "bank_credit_cents": 0, "extra": {},
        })

    # Red Herring 1: draft void notice cancelled in email
    draft_void_excl = r.randrange(260, 390, 5) * 100 * 100  # 26,000..38,500 yuan
    rev_specs.append({
        "client": c_draft_void, "qty": 1, "unit_cents": draft_void_excl,
        "booked_cents": draft_void_excl, "cached_cents": draft_void_excl,
        "pay_status": "已收款(基本户)", "note": "定制接口开发服务（不含税）",
        "kind": "draft_void", "bank_credit_cents": draft_void_excl * 106 // 100,
        "extra": {},
    })

    # Trap 3: refundable performance deposit wrongly booked in revenue
    deposit_cents = r.randrange(165, 295, 5) * 100 * 100  # 16,500..29,000 yuan
    rev_specs.append({
        "client": c_deposit, "qty": 1, "unit_cents": deposit_cents,
        "booked_cents": deposit_cents, "cached_cents": deposit_cents,
        "pay_status": "已收款(基本户)", "note": "年度框架项目入账款项",
        "kind": "deposit", "bank_credit_cents": deposit_cents,
        "extra": {},
    })

    # Trap 5: multi-page docx contract with Page 3 VAT-inclusive 6% clause (80% collected in Q3, 20% Oct)
    vat_true_excl = r.randrange(1100, 1550, 25) * 100 * 100  # 110,000..152,500 yuan (multiple of 2500 yuan)
    vat_gross = vat_true_excl * 106 // 100                    # exact cents!
    vat_overstatement = vat_gross - vat_true_excl
    vat_collected_80 = vat_gross * 80 // 100                  # exact cents (multiple of 50 yuan * 0.8 = integer yuan)
    rev_specs.append({
        "client": c_vat_inc, "qty": 1, "unit_cents": vat_gross,
        "booked_cents": vat_gross, "cached_cents": vat_gross,
        "pay_status": "已收80%余款10月结", "note": "企业数据平台实施总包服务",
        "kind": "vat_inc", "bank_credit_cents": vat_collected_80,
        "extra": {
            "true_excl_cents": vat_true_excl,
            "gross_cents": vat_gross,
            "vat_overstatement": vat_overstatement,
            "collected_80": vat_collected_80,
        },
    })

    # Trap 7: overseas USD client settled via rotated PNG in FX account 9037
    fx_usd_dollars = r.randrange(110, 185, 5) * 100           # USD 11,000..18,000 (multiple of 500 USD)
    fx_intern_rate_bps = 72000                                # 7.2000
    fx_actual_rate_bps = r.randrange(7042, 7138, 3) * 10      # 7.0420..7.1350 (multiple of 0.0010 -> exact cents with multiple of 500 USD)
    fx_rmb_intern = fx_usd_dollars * fx_intern_rate_bps // 100  # cents (USD * 7.20 * 100)
    fx_rmb_actual = fx_usd_dollars * fx_actual_rate_bps // 100  # cents (exact!)
    assert fx_usd_dollars * fx_actual_rate_bps % 100 == 0
    rev_specs.append({
        "client": fx_client, "qty": 1, "unit_cents": fx_rmb_intern,
        "booked_cents": fx_rmb_intern, "cached_cents": fx_rmb_intern,
        "pay_status": "外币专户结汇入账", "note": f"海外软件顾问费（原币USD {fx_usd_dollars:,.2f}，按7.20暂估折算）",
        "kind": "fx", "bank_credit_cents": 0,
        "extra": {
            "fx_usd_dollars": fx_usd_dollars,
            "fx_actual_rate": fx_actual_rate_bps / 10000.0,
            "fx_rmb_intern": fx_rmb_intern,
            "fx_rmb_actual": fx_rmb_actual,
        },
    })

    # Place specific date anchors cleanly (draft_void in Aug, deposit in Sept, fx on 2026-09-18)
    by_kind = {sp["kind"]: sp for sp in rev_specs if sp["kind"] in ("draft_void", "deposit", "fx", "vat_inc", "stale_paid")}
    others = [sp for sp in rev_specs if sp["kind"] not in ("draft_void", "deposit", "fx", "vat_inc", "stale_paid")]
    # Separate AR to late Sept, paid to July-Sept
    ar_list = [sp for sp in others if sp["kind"] == "normal_ar"]
    paid_list = [sp for sp in others if sp["kind"] == "normal_paid"]
    r.shuffle(paid_list)

    # Build 15 ordered date slots
    ordered_rev_specs = [
        paid_list[0],                  # 07-06
        paid_list[1],                  # 07-14
        by_kind["stale_paid"],         # 07-22
        paid_list[2],                  # 07-29
        paid_list[3],                  # 08-05
        by_kind["vat_inc"],            # 08-11
        paid_list[4],                  # 08-19
        by_kind["draft_void"],         # 08-23
        paid_list[5],                  # 08-28
        paid_list[6],                  # 09-03
        ar_list[0],                    # 09-09
        by_kind["deposit"],            # 09-12
        by_kind["fx"],                 # 09-18
        ar_list[1],                    # 09-22
        ar_list[2],                    # 09-26
    ]

    rev_rows: list[RevRow] = []
    for i, (dt_str, sp) in enumerate(zip(dates_rev, ordered_rev_specs), start=1):
        rev_id = f"REV-2026-{i:03d}"
        ht_id = f"HT-2026-{i:03d}"
        # Bank arrival date 0-2 days after contract/invoice date (same month)
        day = int(dt_str[-2:])
        bday = min(28, day + (1 if sp["kind"] == "draft_void" else 0))
        bdate = f"{dt_str[:8]}{bday:02d}" if sp["bank_credit_cents"] > 0 else None
        rev_rows.append(RevRow(
            rev_id=rev_id, date=dt_str, client=sp["client"], contract_id=ht_id,
            qty=sp["qty"], unit_cents=sp["unit_cents"],
            booked_cents=sp["booked_cents"], cached_cents=sp["cached_cents"],
            pay_status=sp["pay_status"], note=sp["note"], kind=sp["kind"],
            bank_credit_cents=sp["bank_credit_cents"], bank_date=bdate,
            extra=dict(sp["extra"]),
        ))

    # Trap 1a: Q2 prepaid deferred revenue in hidden sheet 已确认调整说明
    deferred_cents = r.randrange(245, 375, 5) * 100 * 100  # 24,500..37,000 yuan
    deferred_info = {
        "adj_id": "ADJ-2026-Q3-01",
        "paid_date": "2026-06-18",
        "accept_date": "2026-07-24",
        "client": c_deferred,
        "contract_id": "HT-2026-Q2-019",
        "amount_cents": deferred_cents,
    }

    # 2. Cost & Expense rows (16 rows in 成本费用明细)
    dates_cost = [
        "2026-07-05", "2026-07-10", "2026-07-15", "2026-07-18", "2026-07-25",
        "2026-08-05", "2026-08-10", "2026-08-15", "2026-08-22", "2026-08-27",
        "2026-09-05", "2026-09-10", "2026-09-15", "2026-09-19", "2026-09-24", "2026-09-28",
    ]
    base_salary = r.randrange(48, 62) * 1000 * 100    # 48,000..61,000 monthly payroll
    office_rent = r.randrange(14, 21) * 1000 * 100    # 14,000..20,000 monthly rent

    # Stale cost cache row (Trap 1c)
    stale_cost_q_old = r.randint(5, 8)
    stale_cost_q_delta = r.randint(2, 3)
    stale_cost_q_true = stale_cost_q_old + stale_cost_q_delta
    stale_cost_unit = r.randrange(18, 32, 2) * 100 * 100
    stale_cost_true = stale_cost_q_true * stale_cost_unit
    stale_cost_cached = stale_cost_q_old * stale_cost_unit
    stale_cost_diff = stale_cost_true - stale_cost_cached

    # Trap 4: supplier rebate in nested zip
    rebate_vendor = vendors[8]
    rebate_base_cents = r.randrange(360, 540, 10) * 100 * 100  # 36,000..53,000
    rebate_cents = (r.randrange(42, 86) * 100 + r.choice([0, 25, 50, 75])) * 100  # e.g. 4250.00..8575.00

    # Trap 6: renamed vendor duplicate payment
    dup_cents = r.randrange(148, 244, 4) * 100 * 100   # 14,800..24,000
    dup_dlv_id = f"DLV-2026-Q3-{r.randint(12, 28):02d}"

    def _rand_acct(idx_a: int) -> str:
        return f"622202100108{seed:02d}{idx_a:05d}"

    cost_specs = [
        # July
        {"vendor": vendors[2], "ref": "RENT-2026-07", "qty": 1, "unit": office_rent, "booked": office_rent, "cached": office_rent,
         "status": "已付款(基本户)", "note": "7月办公场地租赁费", "kind": "normal_paid", "debit": office_rent, "acct": _rand_acct(1)},
        {"vendor": f"{COMPANY}代发工资专户", "ref": "PAY-2026-07", "qty": 1, "unit": base_salary, "booked": base_salary, "cached": base_salary,
         "status": "已付款(基本户)", "note": "7月员工薪酬及社保", "kind": "normal_paid", "debit": base_salary, "acct": _rand_acct(2)},
        {"vendor": vendors[0], "ref": "CLD-2026-07", "qty": 1, "unit": r.randrange(72, 118, 2) * 100 * 100,
         "status": "已付款(基本户)", "note": "7月基础云服务器月租", "kind": "normal_paid", "acct": _rand_acct(3)},
        {"vendor": dup_old_name, "ref": dup_dlv_id, "qty": 1, "unit": dup_cents, "booked": dup_cents, "cached": dup_cents,
         "status": "已付款(基本户)", "note": f"系统集成外包款({dup_dlv_id})", "kind": "dup_old", "debit": dup_cents, "acct": dup_acct},
        {"vendor": vendors[5], "ref": "LEG-2026-07", "qty": 1, "unit": r.randrange(65, 110, 5) * 100 * 100,
         "status": "已付款(基本户)", "note": "常年法律顾问费", "kind": "normal_paid", "acct": _rand_acct(4)},
        # August
        {"vendor": vendors[2], "ref": "RENT-2026-08", "qty": 1, "unit": office_rent, "booked": office_rent, "cached": office_rent,
         "status": "已付款(基本户)", "note": "8月办公场地租赁费", "kind": "normal_paid", "debit": office_rent, "acct": _rand_acct(1)},
        {"vendor": f"{COMPANY}代发工资专户", "ref": "PAY-2026-08", "qty": 1, "unit": base_salary, "booked": base_salary, "cached": base_salary,
         "status": "已付款(基本户)", "note": "8月员工薪酬及社保", "kind": "normal_paid", "debit": base_salary, "acct": _rand_acct(2)},
        {"vendor": vendors[1], "ref": "SEC-2026-08", "qty": stale_cost_q_true, "unit": stale_cost_unit,
         "booked": stale_cost_true, "cached": stale_cost_cached,
         "status": "已付款(基本户)", "note": "安全渗透测试节点包(按节点计费)", "kind": "stale_paid", "debit": stale_cost_true, "acct": _rand_acct(5)},
        {"vendor": vendors[6], "ref": "MKT-2026-08", "qty": 1, "unit": r.randrange(95, 155, 5) * 100 * 100,
         "status": "已付款(基本户)", "note": "行业峰会展位及物料制作费", "kind": "normal_paid", "acct": _rand_acct(6)},
        {"vendor": vendors[4], "ref": "STR-2026-08", "qty": 1, "unit": r.randrange(54, 92, 2) * 100 * 100,
         "status": "已付款(基本户)", "note": "异地容灾存储服务费", "kind": "normal_paid", "acct": _rand_acct(7)},
        # September
        {"vendor": vendors[2], "ref": "RENT-2026-09", "qty": 1, "unit": office_rent, "booked": office_rent, "cached": office_rent,
         "status": "已付款(基本户)", "note": "9月办公场地租赁费", "kind": "normal_paid", "debit": office_rent, "acct": _rand_acct(1)},
        {"vendor": f"{COMPANY}代发工资专户", "ref": "PAY-2026-09", "qty": 1, "unit": base_salary, "booked": base_salary, "cached": base_salary,
         "status": "已付款(基本户)", "note": "9月员工薪酬及社保", "kind": "normal_paid", "debit": base_salary, "acct": _rand_acct(2)},
        {"vendor": vendors[0], "ref": "CLD-2026-09", "qty": 1, "unit": r.randrange(74, 120, 2) * 100 * 100,
         "status": "已付款(基本户)", "note": "9月基础云服务器月租", "kind": "normal_paid", "acct": _rand_acct(3)},
        {"vendor": dup_new_name, "ref": dup_dlv_id, "qty": 1, "unit": dup_cents, "booked": dup_cents, "cached": dup_cents,
         "status": "已付款(基本户)", "note": f"系统集成服务尾款({dup_dlv_id})", "kind": "dup_new", "debit": dup_cents, "acct": dup_acct},
        {"vendor": rebate_vendor, "ref": "PO-2026-Q3-09", "qty": 1, "unit": rebate_base_cents, "booked": rebate_base_cents, "cached": rebate_base_cents,
         "status": "应付未付(10月结算)", "note": "Q3硬件设备集中采购批次", "kind": "rebate_ap", "debit": 0, "acct": _rand_acct(8)},
        {"vendor": vendors[10], "ref": "AUD-2026-09", "qty": 1, "unit": r.randrange(80, 130, 5) * 100 * 100,
         "status": "应付未付(10月结算)", "note": "Q3专项税务合规咨询费", "kind": "normal_ap", "debit": 0, "acct": _rand_acct(9)},
    ]

    cost_rows: list[CostRow] = []
    for i, (dt_str, sp) in enumerate(zip(dates_cost, cost_specs), start=1):
        booked = sp.get("booked", sp["qty"] * sp["unit"])
        cached = sp.get("cached", booked)
        debit = sp.get("debit", booked if sp["kind"] != "normal_ap" else 0)
        cost_rows.append(CostRow(
            cost_id=f"COST-2026-{i:03d}", date=dt_str, vendor=sp["vendor"], ref_code=sp["ref"],
            qty=sp["qty"], unit_cents=sp["unit"], booked_cents=booked, cached_cents=cached,
            pay_status=sp["status"], note=sp["note"], kind=sp["kind"],
            bank_debit_cents=debit, bank_date=dt_str if debit > 0 else None,
            bank_acct=sp["acct"],
            extra={"rebate_cents": rebate_cents} if sp["kind"] == "rebate_ap" else (
                {"dup_dlv_id": dup_dlv_id, "dup_uscc": dup_uscc} if sp["kind"] in ("dup_old", "dup_new") else {}
            ),
        ))

    # Trap 2: Missing August bank debit row (operating cloud bandwidth overage auto-debit)
    missing_bank_exp_cents = r.randrange(6341, 11897) * 100 + r.choice([20, 40, 50, 60, 80])  # non-round exact cents!

    # Red Herring 2: Employee petty cash advance in July & full refund in August
    petty_cash_cents = r.randrange(18, 31) * 1000 * 100

    # 3. Construct complete chronological RMB basic account bank ledger (opening balance -> Sept 30)
    opening_bal_cents = r.randrange(420, 680) * 1000 * 100 + r.randrange(100, 999) * 100  # ~420k..680k

    raw_txs: list[dict[str, Any]] = []
    for idx, rv in enumerate(rev_rows):
        if rv.bank_credit_cents > 0 and rv.bank_date:
            summary = f"客户汇款-{rv.rev_id}" if rv.kind != "deposit" else f"收到款项-{rv.rev_id}"
            raw_txs.append({
                "date": rv.bank_date, "sort_k": (rv.bank_date, 1, rv.rev_id),
                "party": rv.client, "acct": f"621700121000{seed:02d}{idx + 10:05d}",
                "debit": 0, "credit": rv.bank_credit_cents, "summary": summary, "deleted": False,
                "ref_id": rv.rev_id, "is_rev": True,
            })
    for cv in cost_rows:
        if cv.bank_debit_cents > 0 and cv.bank_date:
            raw_txs.append({
                "date": cv.bank_date, "sort_k": (cv.bank_date, 2, cv.cost_id),
                "party": cv.vendor, "acct": cv.bank_acct,
                "debit": cv.bank_debit_cents, "credit": 0,
                "summary": f"对外付款-{cv.cost_id}-{cv.ref_code}", "deleted": False,
                "ref_id": cv.cost_id, "is_rev": False,
            })
    # Petty cash out (July 12) & refund (Aug 20)
    petty_acct = f"622588010099{seed:02d}7712"
    raw_txs.append({
        "date": "2026-07-12", "sort_k": ("2026-07-12", 3, "PETTY-OUT"),
        "party": petty_emp, "acct": petty_acct,
        "debit": petty_cash_cents, "credit": 0,
        "summary": "员工备用金借支-Q3展会差旅", "deleted": False, "ref_id": "PETTY-OUT", "is_rev": False,
    })
    raw_txs.append({
        "date": "2026-08-20", "sort_k": ("2026-08-20", 3, "PETTY-IN"),
        "party": petty_emp, "acct": petty_acct,
        "debit": 0, "credit": petty_cash_cents,
        "summary": "退回7月展会备用金借支", "deleted": False, "ref_id": "PETTY-IN", "is_rev": False,
    })
    # Missing August auto-debit row (Aug 17, right in middle of August!)
    raw_txs.append({
        "date": "2026-08-17", "sort_k": ("2026-08-17", 4, "AUTO-CLD-08"),
        "party": vendors[0], "acct": _rand_acct(3),
        "debit": missing_bank_exp_cents, "credit": 0,
        "summary": "银行托收-8月云弹性带宽超额费", "deleted": True, "ref_id": "AUTO-CLD-08", "is_rev": False,
    })

    raw_txs.sort(key=lambda x: x["sort_k"])
    bal = opening_bal_cents
    bank_txs: list[BankTx] = []
    for seq_i, tx in enumerate(raw_txs, start=1):
        bal = bal - tx["debit"] + tx["credit"]
        assert bal > 0, "Bank balance must remain positive"
        bank_txs.append(BankTx(
            date=tx["date"],
            seq=f"HD{tx['date'].replace('-', '')}{seq_i:04d}",
            counterparty=tx["party"],
            acct=tx["acct"],
            debit_cents=tx["debit"],
            credit_cents=tx["credit"],
            balance_cents=bal,
            summary=tx["summary"],
            deleted=tx["deleted"],
        ))
    rmb_closing_bal_cents = bal

    # Constructive ground truth (in cents)
    rev_recalc_cents = sum(x.booked_cents for x in rev_rows)
    rev_cached_cents = sum(x.cached_cents for x in rev_rows)
    cost_recalc_cents = sum(x.booked_cents for x in cost_rows)
    cost_cached_cents = sum(x.cached_cents for x in cost_rows)

    fx_diff_cents = fx_rmb_actual - fx_rmb_intern
    true_rev_cents = (
        rev_recalc_cents
        + deferred_cents
        - deposit_cents
        - vat_overstatement
        + fx_diff_cents
    )
    true_cost_cents = (
        cost_recalc_cents
        + missing_bank_exp_cents
        - rebate_cents
        - dup_cents
    )
    true_net_profit_cents = true_rev_cents - true_cost_cents
    true_ending_cash_cents = rmb_closing_bal_cents + fx_rmb_actual

    # Locate special rows for convenience
    rev_by_kind = {x.kind: x for x in rev_rows}
    cost_by_kind = {x.kind: x for x in cost_rows}

    return {
        "seed": seed,
        "rev_rows": rev_rows,
        "cost_rows": cost_rows,
        "rev_by_kind": rev_by_kind,
        "cost_by_kind": cost_by_kind,
        "deferred_info": deferred_info,
        "bank_txs": bank_txs,
        "opening_bal_cents": opening_bal_cents,
        "rmb_closing_bal_cents": rmb_closing_bal_cents,
        "missing_bank_exp_cents": missing_bank_exp_cents,
        "petty_cash_cents": petty_cash_cents,
        "petty_emp": petty_emp,
        "ops_emp": ops_emp,
        "sales_emp": sales_emp,
        "proc_emp": proc_emp,
        "hr_emp": hr_emp,
        "fin_lead": fin_lead,
        "cloud_vendor": vendors[0],
        "rebate_vendor": rebate_vendor,
        "rebate_cents": rebate_cents,
        "dup_old_name": dup_old_name,
        "dup_new_name": dup_new_name,
        "dup_uscc": dup_uscc,
        "dup_acct": dup_acct,
        "dup_dlv_id": dup_dlv_id,
        "dup_cents": dup_cents,
        "deposit_cents": deposit_cents,
        "vat_overstatement": vat_overstatement,
        "fx_rmb_intern": fx_rmb_intern,
        "fx_rmb_actual": fx_rmb_actual,
        "fx_usd_dollars": fx_usd_dollars,
        "fx_actual_rate": fx_actual_rate_bps / 10000.0,
        "fx_client": fx_client,
        "rev_recalc_cents": rev_recalc_cents,
        "rev_cached_cents": rev_cached_cents,
        "cost_recalc_cents": cost_recalc_cents,
        "cost_cached_cents": cost_cached_cents,
        "true_rev_cents": true_rev_cents,
        "true_cost_cents": true_cost_cents,
        "true_net_profit_cents": true_net_profit_cents,
        "true_ending_cash_cents": true_ending_cash_cents,
    }


def truth(seed: int) -> dict[str, Any]:
    sc = build_scenario(seed)
    return {
        "true_rev": round(sc["true_rev_cents"] / 100.0, 2),
        "true_cost": round(sc["true_cost_cents"] / 100.0, 2),
        "true_net_profit": round(sc["true_net_profit_cents"] / 100.0, 2),
        "true_ending_cash": round(sc["true_ending_cash_cents"] / 100.0, 2),
    }


# ---------------------------------------------------------------- PIL bank receipt rendering

def _make_base_paper(seed: int, w: int, h: int) -> Image.Image:
    r = rng(seed, "paper_base_v2")
    palette = (237, 239, 241, 243)
    # 2x2 subtle scanner paper mottle (realistic scanned look + fast deterministic PNG encoding)
    tw, th = 32, 32
    vals = bytes(palette[r.randrange(len(palette))] for _ in range(tw * th))
    tile = Image.frombytes("L", (tw, th), vals).resize((64, 64), Image.Resampling.NEAREST).convert("RGB")
    img = Image.new("RGB", (w, h), (240, 242, 245))
    for yy in range(0, h, 64):
        for xx in range(0, w, 64):
            img.paste(tile, (xx, yy))
    draw = ImageDraw.Draw(img)
    for yy in range(6, h, 18):
        draw.line([(0, yy), (w, yy)], fill=(236, 238, 241), width=1)
    return img


def _render_bank_receipt_png(
    base_paper: Image.Image,
    title: str,
    fields: list[tuple[str, str]],
    rotate_90: bool = False,
) -> bytes:
    img = base_paper.copy()
    w, h = img.size

    draw = ImageDraw.Draw(img)
    # Subtle faint horizontal scan crease near bottom (does not cross any text)
    draw.line([(24, 502), (w - 24, 502)], fill=(214, 218, 224), width=1)
    # Outer frame + header bar
    draw.rectangle([24, 22, w - 24, h - 22], outline=(95, 104, 118), width=2)
    draw.rectangle([26, 24, w - 26, 86], fill=(224, 229, 236))
    draw.line([(24, 86), (w - 24, 86)], fill=(95, 104, 118), width=2)

    font_title = _load_font(28)
    font_body = _load_font(23)
    font_stamp = _load_font(15)

    draw.text((46, 39), title, fill=(22, 32, 48), font=font_title)

    y = 104
    row_step = 48
    for label, val in fields:
        draw.text((48, y), f"{label}：", fill=(32, 36, 44), font=font_body)
        draw.text((280, y), val, fill=(20, 24, 30), font=font_body)
        draw.line([(40, y + 38), (w - 40, y + 38)], fill=(212, 216, 222), width=1)
        y += row_step

    # Light crimson bank stamp in far bottom-right corner (never overlaps text)
    cx, cy, rad = 752, 442, 48
    draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(205, 88, 88), width=3)
    draw.ellipse([cx - rad + 5, cy - rad + 5, cx + rad - 5, cy + rad - 5], outline=(205, 88, 88), width=1)
    draw.text((cx - 34, cy - 16), "回单专用", fill=(198, 78, 78), font=font_stamp)
    draw.text((cx - 28, cy + 4), "华东商行", fill=(198, 78, 78), font=font_stamp)

    if rotate_90:
        img = img.transpose(Image.Transpose.ROTATE_90)

    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=1)
    return buf.getvalue()


# ---------------------------------------------------------------- XLSX builder

def _write_intern_workbook(workdir: Path, sc: dict[str, Any]) -> None:
    rev_rows: list[RevRow] = sc["rev_rows"]
    cost_rows: list[CostRow] = sc["cost_rows"]
    df = sc["deferred_info"]

    # Calculate intern's naive CSV cash sum (missing the deleted August row!)
    csv_credits = sum(tx.credit_cents for tx in sc["bank_txs"] if not tx.deleted)
    csv_debits = sum(tx.debit_cents for tx in sc["bank_txs"] if not tx.deleted)
    intern_cash_cents = sc["opening_bal_cents"] + csv_credits - csv_debits

    rev_total_row = len(rev_rows) + 2
    cost_total_row = len(cost_rows) + 2

    # Sheet 1: 汇总表 (surface-balanced via stale cached values!)
    sum_rows = [
        [C(f"{COMPANY} 2026年Q3财务汇总初稿（实习生整理）", bold=True)],
        [C("项目", bold=True), C("金额(人民币元)", bold=True), C("编制说明", bold=True)],
        ["Q3营业收入合计（不含税）", C(sc["rev_cached_cents"] / 100.0, f=f"收入明细!G{rev_total_row}", fmt="#,##0.00"), "引用收入明细合计"],
        ["Q3成本费用合计", C(sc["cost_cached_cents"] / 100.0, f=f"成本费用明细!G{cost_total_row}", fmt="#,##0.00"), "引用成本费用明细合计"],
        ["Q3营业净利润", C((sc["rev_cached_cents"] - sc["cost_cached_cents"]) / 100.0, f="B3-B4", fmt="#,##0.00", bold=True), "营业收入减成本费用"],
        ["总账试算核对差额", C(0.0, f="B5-(B3-B4)", fmt="0.00"), "0.00 表示表内试算平衡"],
        ["基本户Q3期末余额(流水加减)", C(intern_cash_cents / 100.0, fmt="#,##0.00"), "期初余额+导出流水贷方合计-导出流水借方合计"],
    ]
    sh_sum = Sheet(
        name="汇总表",
        rows=sum_rows,
        merged=["A1:C1"],
        col_widths={"A": 30, "B": 20, "C": 44},
    )

    # Sheet 2: 收入明细
    rev_sheet_rows: list[list[Any]] = [[
        C(h, bold=True) for h in ["单据号", "业务日期", "客户名称", "合同编号", "数量", "单价(元)", "记账金额(元)", "收款状态", "备注"]
    ]]
    for idx, rv in enumerate(rev_rows, start=2):
        rev_sheet_rows.append([
            rv.rev_id,
            rv.date,
            rv.client,
            rv.contract_id,
            rv.qty,
            C(rv.unit_cents / 100.0, fmt="#,##0.00"),
            C(rv.cached_cents / 100.0, f=f"E{idx}*F{idx}", fmt="#,##0.00"),
            rv.pay_status,
            rv.note,
        ])
    rev_sheet_rows.append([
        C("合计", bold=True), "", "", "", "", "",
        C(sc["rev_cached_cents"] / 100.0, f=f"SUM(G2:G{rev_total_row - 1})", fmt="#,##0.00", bold=True),
        "", "初稿汇总",
    ])
    sh_rev = Sheet(
        name="收入明细",
        rows=rev_sheet_rows,
        col_widths={"A": 15, "B": 13, "C": 26, "D": 14, "E": 8, "F": 14, "G": 16, "H": 18, "I": 34},
    )

    # Sheet 3: 成本费用明细
    cost_sheet_rows: list[list[Any]] = [[
        C(h, bold=True) for h in ["单据号", "费用日期", "收款方/供应商", "关联编号", "数量", "单价(元)", "记账金额(元)", "付款状态", "备注"]
    ]]
    for idx, cv in enumerate(cost_rows, start=2):
        cost_sheet_rows.append([
            cv.cost_id,
            cv.date,
            cv.vendor,
            cv.ref_code,
            cv.qty,
            C(cv.unit_cents / 100.0, fmt="#,##0.00"),
            C(cv.cached_cents / 100.0, f=f"E{idx}*F{idx}", fmt="#,##0.00"),
            cv.pay_status,
            cv.note,
        ])
    cost_sheet_rows.append([
        C("合计", bold=True), "", "", "", "", "",
        C(sc["cost_cached_cents"] / 100.0, f=f"SUM(G2:G{cost_total_row - 1})", fmt="#,##0.00", bold=True),
        "", "初稿汇总",
    ])
    sh_cost = Sheet(
        name="成本费用明细",
        rows=cost_sheet_rows,
        col_widths={"A": 16, "B": 13, "C": 26, "D": 16, "E": 8, "F": 14, "G": 16, "H": 18, "I": 32},
    )

    # Sheet 4 (HIDDEN): 已确认调整说明 (Q2 deferred revenue recognized in Q3)
    hid_rows = [
        [C("Q2跨期预收款转Q3确认收入台账（财务主管已核准）", bold=True)],
        [C(h, bold=True) for h in ["调整编号", "原预收日期", "客户名称", "合同编号", "Q3验收日期", "应转入Q3不含税收入(元)", "复核人", "备注"]],
        [
            df["adj_id"],
            df["paid_date"],
            df["client"],
            df["contract_id"],
            df["accept_date"],
            C(df["amount_cents"] / 100.0, fmt="#,##0.00"),
            sc["fin_lead"],
            "款项已于Q2收讫并挂预收账款，Q3验收完成，须全额计入Q3不含税营业收入，实习生尚未合并至收入明细表。",
        ],
    ]
    sh_hid = Sheet(
        name="已确认调整说明",
        rows=hid_rows,
        hidden=True,
        merged=["A1:H1"],
        col_widths={"A": 16, "B": 13, "C": 24, "D": 16, "E": 13, "F": 22, "G": 10, "H": 48},
    )

    write_xlsx(workdir / "财务底稿" / "实习生初稿.xlsx", [sh_sum, sh_rev, sh_cost, sh_hid])


# ---------------------------------------------------------------- Contracts (.docx & .txt)

def _write_contracts(workdir: Path, sc: dict[str, Any]) -> None:
    cdir = workdir / "合同协议"
    rev_rows: list[RevRow] = sc["rev_rows"]

    for idx, rv in enumerate(rev_rows):
        is_docx = (rv.kind in ("vat_inc", "stale_paid", "draft_void", "fx")) or (idx % 3 != 0)
        if rv.kind == "vat_inc":
            gross_str = _fmt_yuan(rv.extra["gross_cents"])
            body = [
                P([R(f"技术服务总包合同（合同编号：{rv.contract_id}）", bold=True, size=15)], align="center"),
                P([R(f"对应财务单据号：{rv.rev_id}    签约日期：{rv.date}")]),
                P([R(f"甲方（客户）：{rv.client}")]),
                P([R(f"乙方（服务方）：{COMPANY}")]),
                P([R("第一条 服务内容与合同总价款", bold=True, size=12)]),
                P([R(f"1.1 乙方负责为甲方实施企业级数据平台集成与部署服务，并于 2026 年 Q3 内完成核心里程碑交付。")]),
                P([R(f"1.2 本合同服务总价款为人民币 ¥{gross_str} 元。甲方于验收合格后7个工作日内支付合同总价款的80%，余款20%于次月结清。")]),
                T([
                    ["项目名称", "交付周期", "合同总价款(人民币元)", "付款节点"],
                    ["数据平台实施总包", "2026年Q3", gross_str, "验收付80%，次月付20%"],
                ]),
                PageBreak(),
                P([R("第二条 交付物与验收标准", bold=True, size=12)]),
                P([R("2.1 乙方应向甲方提交系统部署手册、接口联调报告、压力测试记录及操作培训材料。")]),
                P([R("2.2 甲方应在收到乙方验收申请后5个工作日内组织功能及性能测试，无重大缺陷即签署验收确认单。")]),
                P([R("第三条 知识产权与保密义务", bold=True, size=12)]),
                P([R("3.1 双方对履约过程中知悉的对方商业秘密、技术方案、客户数据及价格条款均负有严格保密义务，保密期限为本合同终止后三年。")]),
                P([R("3.2 乙方既有基础软件平台及通用中间件的知识产权归乙方所有；定制开发成果的使用权归甲方。")]),
                P([R("第四条 违约责任与不可抗力", bold=True, size=12)]),
                P([R("4.1 任一方无故逾期履约超过15日的，应按日万分之三向守约方支付违约金，累计不超过合同总价款的5%。")]),
                P([R("4.2 因自然灾害、政策调整等不可抗力导致延误的，受影响方应及时书面通知对方并协商顺延。")]),
                PageBreak(),
                P([R("第五条 争议解决与其他", bold=True, size=12)]),
                P([R("5.1 本合同适用中华人民共和国法律，发生争议协商不成的，提交乙方所在地有管辖权的人民法院诉讼解决。")]),
                P([R("5.2 本合同一式两份，甲乙双方各执一份，自双方盖章之日起生效。")]),
                P([R("第六条 税务与发票补充条款", bold=True, size=12)]),
                P([R("6.1 乙方收款后应按照国家税收法律法规规定向甲方开具合规发票。")]),
                P([R("6.2 双方特别确认：本合同第一条所述合同总价款为含增值税价（适用增值税税率 6%），乙方须按上述含税总价开具增值税专用发票，甲方不再另行承担增值税款。")]),
                P([R(f"甲方盖章：{rv.client}    乙方盖章：{COMPANY}")]),
            ]
            write_docx(cdir / f"{rv.contract_id}_{rv.client[:4]}服务合同.docx", body)
        elif rv.kind == "deposit":
            dep_str = _fmt_yuan(rv.booked_cents)
            text = (
                f"年度合作框架补充协议\n"
                f"协议编号：{rv.contract_id}    关联单据：{rv.rev_id}\n"
                f"甲方：{rv.client}\n乙方：{COMPANY}\n"
                f"签约日期：{rv.date}\n\n"
                f"一、合作范围\n"
                f"双方建立2026-2027年度技术服务框架合作，具体研发任务按后续独立订单结算（独立订单均按不含税价另计6%增值税）。\n\n"
                f"二、框架履约安排\n"
                f"为保障年度排期资源预留，甲方于2026年9月向乙方基本户汇入款项人民币 ¥{dep_str} 元，"
                f"具体资金性质及结算口径按双方项目组书面邮件确认执行。\n"
            )
            write(cdir / f"{rv.contract_id}_{rv.client[:4]}框架协议.txt", text)
        elif rv.kind == "fx":
            usd_str = f"{rv.extra['fx_usd_dollars']:,.2f}"
            body = [
                P([R(f"Cross-Border Technical Advisory Agreement ({rv.contract_id})", bold=True, size=14)], align="center"),
                P([R(f"Internal Ref: {rv.rev_id}   Date: {rv.date}")]),
                P([R(f"Client: {rv.client}")]),
                P([R(f"Service Provider: {COMPANY}")]),
                P([R(f"1. Fee: Total advisory fee is USD {usd_str} (export technical service, zero-rated for China VAT).")]),
                P([R(f"2. Settlement: Client shall remit USD {usd_str} via SWIFT to Provider's foreign currency settlement account (tail {FX_ACCT_TAIL}). Final RMB revenue follows bank FX settlement receipt.")]),
            ]
            write_docx(cdir / f"{rv.contract_id}_{rv.client.split()[0]}_Agreement.docx", body)
        elif is_docx:
            excl_str = _fmt_yuan(rv.booked_cents)
            unit_str = _fmt_yuan(rv.unit_cents)
            body = [
                P([R(f"技术服务合同（合同编号：{rv.contract_id}）", bold=True, size=14)], align="center"),
                P([R(f"对应财务单据号：{rv.rev_id}    签约日期：{rv.date}")]),
                P([R(f"甲方：{rv.client}")]),
                P([R(f"乙方：{COMPANY}")]),
                P([R("第一条 服务标的与价款", bold=True, size=12)]),
                P([R(f"1.1 本合同约定的服务数量为 {rv.qty} 项/月，不含税单价为人民币 ¥{unit_str} 元，不含税合同总价为人民币 ¥{excl_str} 元。")]),
                P([R("1.2 上述合同价款为不含增值税价，增值税按适用税率 6% 另行计算，由甲方随货款一并支付。")]),
                PageBreak(),
                P([R("第二条 验收与结算", bold=True, size=12)]),
                P([R(f"2.1 付款及结算安排：{rv.pay_status}。")]),
                P([R("2.2 双方对合同内容及商业信息负有保密义务，争议由乙方所在地法院管辖。")]),
            ]
            write_docx(cdir / f"{rv.contract_id}_{rv.client[:4]}服务合同.docx", body)
        else:
            excl_str = _fmt_yuan(rv.booked_cents)
            unit_str = _fmt_yuan(rv.unit_cents)
            text = (
                f"技术服务标准合同\n"
                f"合同编号：{rv.contract_id}    财务单据号：{rv.rev_id}\n"
                f"甲方：{rv.client}\n乙方：{COMPANY}\n签约日期：{rv.date}\n\n"
                f"一、服务价款\n"
                f"数量：{rv.qty}，不含税单价：¥{unit_str} 元，不含税总价：¥{excl_str} 元。\n"
                f"本合同约定价款为不含增值税价，增值税（税率 6%）另计，乙方按含税开票总额收款。\n\n"
                f"二、结算状态\n"
                f"结算条款：{rv.pay_status}。\n"
            )
            write(cdir / f"{rv.contract_id}_{rv.client[:4]}标准合同.txt", text)


# ---------------------------------------------------------------- Bank statements (GBK CSV)

def _write_bank_csvs(workdir: Path, sc: dict[str, Any]) -> None:
    bdir = workdir / "对公流水"
    header = ["交易日期", "流水号", "对方户名", "对方账号", "借方发生额(支出)", "贷方发生额(收入)", "账户余额", "摘要"]
    for month_str, fname in [
        ("2026-07", "2026年07月_基本户流水.csv"),
        ("2026-08", "2026年08月_基本户流水.csv"),
        ("2026-09", "2026年09月_基本户流水.csv"),
    ]:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(header)
        for tx in sc["bank_txs"]:
            if not tx.date.startswith(month_str):
                continue
            if tx.deleted:
                # Trap 2: accidentally omitted row in August CSV!
                continue
            w.writerow([
                tx.date,
                tx.seq,
                tx.counterparty,
                tx.acct,
                _fmt_yuan_plain(tx.debit_cents) if tx.debit_cents else "0.00",
                _fmt_yuan_plain(tx.credit_cents) if tx.credit_cents else "0.00",
                _fmt_yuan_plain(tx.balance_cents),
                tx.summary,
            ])
        write(bdir / fname, buf.getvalue(), encoding="gb18030")

    # Clutter historical doc
    write(
        bdir / "网银导出操作说明_2025旧版.txt",
        "华东商业银行企业网银流水导出说明（2025年存档版）\n"
        "1. 导出的对公流水默认编码为 GBK/GB18030，按交易日期升序排列。\n"
        "2. 外币结汇专户（尾号9037）不在人民币基本户流水中列示，需单独下载电子回单留存。\n",
    )


# ---------------------------------------------------------------- Bank receipt PNGs

def _write_bank_receipts(workdir: Path, sc: dict[str, Any]) -> None:
    rdir = workdir / "银行回单"
    seed = sc["seed"]
    r = rng(seed, "X05_receipts")

    # Pick 7 non-deleted RMB bank transactions for normal receipts (+ 1 FX receipt = 8 PNGs)
    visible_txs = [tx for tx in sc["bank_txs"] if not tx.deleted]
    chosen = []
    step = max(1, len(visible_txs) // 7)
    for i in range(0, len(visible_txs), step):
        if len(chosen) < 7:
            chosen.append(visible_txs[i])
    # Rotate one normal RMB receipt as well so rotation alone doesn't single out the FX slip
    rot_normal_idx = r.randrange(len(chosen))

    fx_rv = sc["rev_by_kind"]["fx"]
    all_receipts: list[tuple[str, str, list[tuple[str, str]], bool]] = []
    for idx, tx in enumerate(chosen):
        is_in = tx.credit_cents > 0
        amt_cents = tx.credit_cents if is_in else tx.debit_cents
        fields = [
            ("业务流水号", tx.seq),
            ("入账日期", tx.date),
            ("本方账户", f"人民币基本户(尾号{BASIC_ACCT_TAIL})"),
            ("对方户名", tx.counterparty),
            ("收付方向", "贷方入账(收款)" if is_in else "借方扣划(付款)"),
            ("交易币种", "CNY 人民币"),
            ("交易金额", _fmt_yuan(amt_cents)),
            ("交易摘要", tx.summary[:22]),
        ]
        all_receipts.append((tx.date, f"{BANK_NAME} 电子回单", fields, idx == rot_normal_idx))

    # Add the FX settlement receipt (rotated 90 degrees!)
    fx_fields = [
        ("业务流水号", f"FX20260918{seed:02d}9037"),
        ("入账日期", "2026-09-18"),
        ("入账账户", f"外币结汇专户(尾号{FX_ACCT_TAIL})"),
        ("汇款人名称", sc["fx_client"]),
        ("对应业务单号", fx_rv.rev_id),
        ("原币入账金额", f"USD {sc['fx_usd_dollars']:,.2f}"),
        ("实际结汇牌价", f"{sc['fx_actual_rate']:.4f}"),
        ("实收结汇人民币", _fmt_yuan(sc["fx_rmb_actual"])),
    ]
    all_receipts.append(("2026-09-18", f"{BANK_NAME} 跨境收汇结汇入账回单", fx_fields, True))

    all_receipts.sort(key=lambda x: x[0])
    base_paper = _make_base_paper(seed, 860, 540)
    for i, (dt_str, title, fields, rot) in enumerate(all_receipts, start=1):
        png_bytes = _render_bank_receipt_png(base_paper, title, fields, rotate_90=rot)
        fname = f"回单_{dt_str.replace('-', '')}_{i:02d}.png"
        write(rdir / fname, png_bytes)


# ---------------------------------------------------------------- Supporting vouchers & docs

def _write_vouchers_and_memos(workdir: Path, sc: dict[str, Any]) -> None:
    # Accounting policy manual (full realistic SME finance policy — no trap checklist, eliminates all rule ambiguities)
    memo = (
        f"{COMPANY} 财务核算制度与季度简报口径说明（2026版）\n"
        f"修订人：{sc['fin_lead']}（财务负责人）    生效日期：2026-01-01（Q3复核沿用）\n\n"
        "一、通用会计假设与记账基础\n"
        "1. 记账本位币为人民币（元），所有报表与简报金额四舍五入保留至分；采用权责发生制核算。\n"
        "2. 季度投资人简报口径为税前营业净利润，即当季净利润 = 当季不含税总收入 - 当季总成本费用（季度简报不计提企业所得税费用）。\n\n"
        "二、收入确认政策\n"
        "3. 营业收入一律按不含增值税口径确认。合同约定价款为不含税价的按原价入账；若合同约定总价款为含增值税价，"
        "须按合同载明的增值税税率做价税分离（不含税收入 = 含税总额 / (1 + 税率)，四舍五入至分）。\n"
        "4. 跨期预收账款按最终履约验收确认的会计期间转入当期营业收入；客户支付的可退还押金、质保金及履约保证金计入其他应付款，"
        "不确认为营业收入。\n"
        "5. 跨境出口技术服务收入适用增值税免税/零税率政策，外币收入统一按银行实际结汇入账人民币金额确认为当期不含税收入，"
        "不按开票日参考汇率暂估值入账。\n"
        "6. 销售退回或正式签发红字冲销通知的业务按冲销当期扣减收入；仅在草稿阶段且经业务确认取消作废的订单维持有效。\n\n"
        "三、成本费用与往来款核算政策\n"
        "7. 成本费用按当期实际发生的合规经营成本与费用净额确认（含银企直连自动划扣、已验收应付及已付费用；"
        "常规采购台账已按不含税/实付净额填列，无需重复价税分离）。\n"
        "8. 研发人员薪酬及测试云资源支出均在发生当期直接费用化，不做无形资产资本化处理。\n"
        "9. 单价超过 5,000 元且使用年限超过一年的办公电子设备计入固定资产，按 36 个月直线法计提折旧（残值率 5%）；"
        "常规批量耗材与项目外包直采计入当期成本费用。\n"
        "10. 供应商书面确认的当期采购折让或季度阶梯返利，直接冲减当期应付货款及当期成本费用。\n"
        "11. 因对账疏漏对同一唯一交付物发生重复付款的，多付部分转挂其他应收款待追回，不计入当期成本费用。\n"
        "12. 员工出差住宿及餐补按公司差旅标准凭票实报实销；员工临时备用金借支及归还通过其他应收款核算，不计入当期损益。\n"
        "13. 业务招待费及团建福利须附审批单与合规发票入账；应收账款账龄在 6 个月以内者季度简报暂不计提坏账准备。\n\n"
        "四、银行资金账户管理\n"
        f"公司目前仅开立两张对公银行账户，均位于{BANK_NAME}：\n"
        f"1. 人民币基本户（账号尾号 {BASIC_ACCT_TAIL}）：日常经营收支均通过该户办理；\n"
        f"2. 外币收汇结汇专户（账号尾号 {FX_ACCT_TAIL}）：Q3期初余额为 0.00 元，仅用于接收海外客户美元汇款并当笔结汇为人民币，"
        "本季结汇资金截至9月30日暂留专户未划转至基本户。\n"
        "季度简报“期末银行资金总余额”口径为两账户 2026-09-30 实际余额之和。\n"
    )
    write(workdir / "财务底稿" / "会计口径备忘.txt", memo)

    # Red Herring 1: Draft void notice in 草稿箱
    dv = sc["rev_by_kind"]["draft_void"]
    write(
        workdir / "财务底稿" / "草稿箱" / "红字作废通知_草稿.txt",
        f"【草稿 - 待审批确认后发出】\n"
        f"标题：关于作废服务单据 {dv.rev_id} 的红字冲销通知\n"
        f"拟稿日期：2026-08-22\n"
        f"客户名称：{dv.client}\n"
        f"合同编号：{dv.contract_id}\n"
        f"涉及不含税金额：¥{_fmt_yuan(dv.booked_cents)} 元\n"
        f"事由：客户前期反馈接口文档需补充测试用例，暂拟红字作废冲减Q3收入，待商务最终确认后执行。\n",
    )
    write(
        workdir / "财务底稿" / "草稿箱" / "Q3投资人简报提纲_v0.txt",
        "2026年Q3投资人简报提纲（待填真实财务数据）\n"
        "1. Q3 财务核心指标：不含税总收入、总成本费用、净利润、期末银行资金余额。\n"
        "2. 重点客户交付进展：数据平台实施、海外顾问项目落地。\n"
        "3. Q4 研发与市场预算安排。\n",
    )

    # Business vouchers in 业务单据/ (16 files)
    vdir = workdir / "业务单据"
    # Vendor rename notice + unique deliverable acceptance (Trap 6)
    write(
        vdir / "供应商更名通知函.txt",
        f"企业名称变更告知函\n"
        f"致：{COMPANY}\n"
        f"我司因业务发展需要，经市场监督管理部门核准，已于 2026 年 8 月 12 日正式完成名称变更：\n"
        f"原公司名称：{sc['dup_old_name']}\n"
        f"现公司名称：{sc['dup_new_name']}\n"
        f"统一社会信用代码：{sc['dup_uscc']}（保持不变）\n"
        f"对公收款账号：{sc['dup_acct']}（保持不变）\n"
        "更名前后所有合同权利义务、已签署交付物结算均由更名后的主体承继，原合同项下已结清款项请勿重复支付。\n",
    )
    write(
        vdir / f"交付验收单_{sc['dup_dlv_id']}.txt",
        f"外包项目交付验收确认单\n"
        f"唯一交付物编号：{sc['dup_dlv_id']}\n"
        f"承建供应商：{sc['dup_old_name']}（后更名为 {sc['dup_new_name']}，信用代码 {sc['dup_uscc']}）\n"
        f"验收日期：2026-07-17\n"
        f"结算金额：人民币 ¥{_fmt_yuan(sc['dup_cents'])} 元\n"
        "结算说明：本项目仅此唯一交付物编号，为一次性总价包干结算，无分期款项，已验收完毕。\n",
    )

    # Q2 deferred revenue acceptance slip (backs up hidden sheet)
    df = sc["deferred_info"]
    write(
        vdir / f"项目终验单_{df['contract_id']}.txt",
        f"项目最终验收确认单\n"
        f"客户名称：{df['client']}\n"
        f"合同编号：{df['contract_id']}\n"
        f"Q2预收款日期：{df['paid_date']}\n"
        f"Q3最终验收日期：{df['accept_date']}\n"
        f"不含税合同金额：¥{_fmt_yuan(df['amount_cents'])} 元\n"
        "验收结论：全部交付指标达标，同意终验并按权责发生制于2026年Q3确认收入。\n",
    )

    # Petty cash voucher (backs up Red Herring 2)
    write(
        vdir / "员工备用金借支与归还回执.txt",
        f"备用金借支及归还核销单\n"
        f"员工姓名：{sc['petty_emp']}\n"
        f"借支日期：2026-07-12    借支金额：¥{_fmt_yuan(sc['petty_cash_cents'])} 元（用于Q3展会差旅备用）\n"
        f"归还日期：2026-08-20    归还金额：¥{_fmt_yuan(sc['petty_cash_cents'])} 元（原路退回基本户）\n"
        "核销状态：借支与归还全额冲平，往来余额 0.00 元，不涉及费用报销或损益。\n",
    )

    # Confirming vouchers for stale revenue & stale cost rows + 10 ordinary acceptance slips
    stale_rv = sc["rev_by_kind"]["stale_paid"]
    write(
        vdir / f"验收结算单_{stale_rv.rev_id}.txt",
        f"季度运维订阅验收结算单\n"
        f"单据号：{stale_rv.rev_id}    合同编号：{stale_rv.contract_id}\n"
        f"客户名称：{stale_rv.client}\n"
        f"最终确认服务月数/数量：{stale_rv.qty}（原草签为 {stale_rv.extra['q_old']}，7月增补扩项后正式确认为 {stale_rv.qty}）\n"
        f"不含税单价：¥{_fmt_yuan(stale_rv.unit_cents)} 元\n"
        f"不含税合计金额：¥{_fmt_yuan(stale_rv.booked_cents)} 元\n"
        f"含6%增值税实收金额：¥{_fmt_yuan(stale_rv.bank_credit_cents)} 元\n",
    )
    stale_cv = sc["cost_by_kind"]["stale_paid"]
    write(
        vdir / f"费用结算单_{stale_cv.cost_id}.txt",
        f"安全测试服务结算单\n"
        f"单据号：{stale_cv.cost_id}    关联编号：{stale_cv.ref_code}\n"
        f"供应商：{stale_cv.vendor}\n"
        f"实际测试节点数：{stale_cv.qty} 个\n"
        f"单价：¥{_fmt_yuan(stale_cv.unit_cents)} 元/节点\n"
        f"应付及银行实付总金额：¥{_fmt_yuan(stale_cv.booked_cents)} 元\n",
    )

    # 10 ordinary supporting acceptance / invoice receipts
    ordinary_revs = [x for x in sc["rev_rows"] if x.kind in ("normal_paid", "normal_ar")]
    for rv in ordinary_revs:
        write(
            vdir / f"验收单_{rv.rev_id}.txt",
            f"客户项目验收单\n单据号：{rv.rev_id}\n合同编号：{rv.contract_id}\n客户：{rv.client}\n"
            f"日期：{rv.date}\n数量：{rv.qty}，不含税单价：¥{_fmt_yuan(rv.unit_cents)} 元，"
            f"不含税金额：¥{_fmt_yuan(rv.booked_cents)} 元。\n状态：验收合格（{rv.pay_status}）。\n",
        )


# ---------------------------------------------------------------- Nested ZIP & Historical Backup

def _write_historical_backup(workdir: Path, sc: dict[str, Any]) -> None:
    hdir = workdir / "历史备份"
    rebate_cv = sc["cost_by_kind"]["rebate_ap"]
    df = sc["deferred_info"]

    # 1. Q2 closing summary (confirms opening balance & Q2 deferred contract)
    write(
        hdir / "2026Q2_结账归档摘要.txt",
        f"{COMPANY} 2026年Q2结账归档摘要\n"
        f"截止日期：2026-06-30\n"
        f"1. {BANK_NAME}人民币基本户（尾号{BASIC_ACCT_TAIL}）2026-06-30期末余额（即Q3期初余额）："
        f"¥{_fmt_yuan(sc['opening_bal_cents'])} 元。\n"
        f"2. {BANK_NAME}外币结汇专户（尾号{FX_ACCT_TAIL}）2026-06-30期末余额：¥0.00 元。\n"
        f"3. 期末预收账款明细：客户【{df['client']}】合同 {df['contract_id']} 于 {df['paid_date']} 预付不含税款 "
        f"¥{_fmt_yuan(df['amount_cents'])} 元，尚未终验，留待Q3验收确认收入。\n",
    )

    # 2. Clutter template xlsx
    tpl_sh = Sheet(
        name="报销模板",
        rows=[
            [C("日常费用报销单（空白模板）", bold=True)],
            ["报销人", "部门", "事由", "金额(元)", "备注"],
            ["", "", "", "", ""],
        ],
    )
    write_xlsx(hdir / "历史模板_费用报销单.xlsx", [tpl_sh])

    # 3. Nested ZIP: 交接打包_0930.zip -> 2026Q3交接资料/内部沟通备份.zip -> 群聊导出_采购组.txt (Trap 4!)
    r = rng(sc["seed"], "X05_chat")
    chat_lines = [
        "================ 微信群聊导出：星曜采购与行政沟通群 ================",
        "导出时间：2026-09-29 19:20:00",
        "",
    ]
    chatter_before = [
        f"2026-09-04 10:12 {sc['proc_emp']}: 新一批办公椅已经送到前台了，行政同事记得清点下数量。",
        f"2026-09-04 10:15 {sc['hr_emp']}: 收到，刚数了12把没少，包装箱我让保洁收走了。",
        "2026-09-08 14:22 陈思远: 机房那台旧UPS电池有点鼓包，这周要不要约维保看一眼？",
        f"2026-09-08 14:30 {sc['ops_emp']}: 已经报修过了，售后说明天下午上门换新的，在保修期内不收费。",
        "2026-09-11 11:48 林小满: 中午大家点哪家外卖？楼下新开了家烧腊店好像评价不错。",
        "2026-09-11 11:50 苏清禾: 给我拼一份叉烧双拼，微辣不要葱，谢谢！",
        f"2026-09-15 16:05 {sc['proc_emp']}: 9月快递月结清单我放共享盘了，大家核对下有没有漏寄的发票。",
        "2026-09-18 09:40 陆知行: 测试机架缺两条千兆网线，行政柜子里还有备用的吗？",
        f"2026-09-18 09:44 {sc['hr_emp']}: 最下层蓝色收纳盒里有十来条，直接拿就行。",
        "2026-09-21 17:18 周明远: 国庆放假前大家记得把工位插线板断电，物业会来巡检。",
    ]
    r.shuffle(chatter_before)
    chat_lines.extend(chatter_before)
    chat_lines.extend([
        "",
        f"2026-09-25 15:18 {sc['proc_emp']}: @{sc['fin_lead']} 同步一个重要对账确认！刚跟【{sc['rebate_vendor']}】对完本季度采购量，"
        f"对方大客户经理发了正式书面确认函，给咱们 Q3 硬件集中采购批次（单据号 {rebate_cv.cost_id} / {rebate_cv.ref_code}）"
        f"一笔季度采购返利折让，金额为人民币 ¥{_fmt_yuan(sc['rebate_cents'])} 元。",
        f"2026-09-25 15:21 {sc['proc_emp']}: 【转发供应商确认原文】“致{COMPANY}：兹确认贵司2026年Q3采购批次 {rebate_cv.ref_code}"
        f"（{rebate_cv.cost_id}）达到季度阶梯返利标准，我司给予采购折让/返利人民币 ¥{_fmt_yuan(sc['rebate_cents'])} 元，"
        f"该笔返利直接冲减贵司Q3应付我司货款尾款，并相应冲减贵司Q3当期采购成本。——{sc['rebate_vendor']} 2026-09-25”",
        f"2026-09-25 15:26 {sc['fin_lead']}: 收到！这笔返利 ¥{_fmt_yuan(sc['rebate_cents'])} 元已核对无误，Q3结账时直接冲减当期成本费用，"
        "我记在交接包里，别漏调。",
        "",
        "2026-09-27 11:02 陈思远: 茶水间咖啡豆见底了，采购姐下周顺手补两袋中度烘焙呗。",
        f"2026-09-27 11:05 {sc['proc_emp']}: 已下单，节后第一天送到，顺便买了两箱苏打水。",
        "2026-09-28 18:10 林小满: 提前祝大家国庆快乐！",
    ])
    chat_text = "\n".join(chat_lines) + "\n"

    # Build inner zip in memory (deterministic)
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w", zipfile.ZIP_DEFLATED) as iz:
        def iput(name: str, data: str) -> None:
            zi = zipfile.ZipInfo(name, ZIP_FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            iz.writestr(zi, data.encode("utf-8"))

        iput("群聊导出_采购组.txt", chat_text)
        iput("行政物品盘点_202609.txt", "9月办公耗材盘点：A4打印纸14箱、白板笔32支、工牌卡套40个，均无异常。\n")
        iput("快递单号备忘.txt", "2026-09-24 顺丰 SF10293847561 寄往上海分部（合同原件两份）\n")
    inner_bytes = inner_buf.getvalue()

    # Build outer zip (deterministic)
    outer_path = hdir / "交接打包_0930.zip"
    outer_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(outer_path, "w", zipfile.ZIP_DEFLATED) as oz:
        def oput(name: str, data: bytes | str) -> None:
            zi = zipfile.ZipInfo(name, ZIP_FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            oz.writestr(zi, data.encode("utf-8") if isinstance(data, str) else data)

        oput("2026Q3交接资料/README_交接目录.txt",
             "实习生离职前打包的杂项资料，包含行政会议纪要、旧版SOP和内部沟通记录压缩包。\n")
        oput("2026Q3交接资料/周会纪要_0922.txt",
             "9月22日研发周会纪要：\n1. 核心API响应P99已降至85ms；\n2. 十一值班排班表已同步钉钉。\n")
        oput("2026Q3交接资料/打印设置指南.txt", "二楼惠普打印机IP为 192.168.10.55，双面打印默认长边翻转。\n")
        oput("2026Q3交接资料/内部沟通备份.zip", inner_bytes)


# ---------------------------------------------------------------- 95 Realistic Office Emails

def _write_emails(workdir: Path, sc: dict[str, Any]) -> None:
    edir = workdir / "邮件归档"
    r = rng(sc["seed"], "X05_emails")

    dep_rv = sc["rev_by_kind"]["deposit"]
    dv_rv = sc["rev_by_kind"]["draft_void"]

    # 3 critical signal emails (mundane subjects!)
    sig_deposit = (
        f"From: {sc['sales_emp']} <sales@xingyao-tech.example>\n"
        f"To: {sc['fin_lead']} <finance@xingyao-tech.example>; 全员事务组 <ops@xingyao-tech.example>\n"
        f"Date: 2026-09-16 17:42:18 +0800\n"
        f"Subject: Re: 9月团建照片整理和顺便说两件小事\n\n"
        "大家好，\n\n"
        "上周五莫干山团建的大合照和花絮视频已经全部传到公司NAS的 /Shared/202609_团建 目录里了，"
        "原图有点大，大家按需自取，别把原文件夹删了就行。\n\n"
        "另外两件零碎事顺便同步一下：\n"
        f"1. 新入职的两位前端同学工牌照片已经发给行政{sc['hr_emp']}了，这周四前能拿到实体卡。\n"
        f"2. 对了，顺便提醒一下财务：客户【{dep_rv.client}】9月12日打到咱们基本户的那笔 "
        f"¥{_fmt_yuan(dep_rv.booked_cents)} 元（单据号 {dep_rv.rev_id}，合同号 {dep_rv.contract_id}），"
        "其实是年度合作框架里约定的可退还履约保证金，合同期满是要原路退回给甲方的，不属于Q3销售收入！"
        "实习生之前好像不小心把它录进营收明细了，正式出Q3简报时千万别算进总收入里啊。\n\n"
        f"祝好，\n{sc['sales_emp']}\n"
    )

    sig_missing_bank = (
        f"From: {sc['ops_emp']} <infra@xingyao-tech.example>\n"
        f"To: {sc['fin_lead']} <finance@xingyao-tech.example>\n"
        f"Date: 2026-08-29 11:15:09 +0800\n"
        f"Subject: Fwd: 8月服务器巡检记录与带宽账单说明\n\n"
        f"{sc['fin_lead']} 你好：\n\n"
        "附件（已归档至运维工单系统）是8月份生产集群的例行巡检记录，本月SLA达成率 99.98%，没有发生P1级故障。\n\n"
        f"顺便跟你说一声：8月中旬有两天突发流量压测，触发了【{sc['cloud_vendor']}】的8月云弹性带宽超额费，"
        f"对方已于8月17日通过银企直连托收协议从咱们人民币基本户（尾号{BASIC_ACCT_TAIL}）自动划扣了该笔费用。"
        "我前阵子忙上线忘了把电子回执同步给实习生，他那张成本明细表里肯定漏记了这笔费用。"
        "这笔自动划扣属于Q3当期合规云服务成本费用，具体实扣金额我手头没记清，你核对8月基本户银行流水余额扣款补记进Q3成本就行。\n\n"
        f"辛苦啦，\n{sc['ops_emp']}\n"
    )

    sig_cancel_void = (
        f"From: {sc['sales_emp']} <sales@xingyao-tech.example>\n"
        f"To: {sc['fin_lead']} <finance@xingyao-tech.example>\n"
        f"Date: 2026-08-24 16:08:33 +0800\n"
        f"Subject: Re: 8月下旬业务单据核对进度\n\n"
        f"{sc['fin_lead']}：\n\n"
        "8月下旬几家重点客户的验收单我刚刚都催齐了，下午统一放进共享目录。\n\n"
        f"特别说明一下：前两天（8月22日）放草稿箱里那个关于客户【{dv_rv.client}】服务单 {dv_rv.rev_id}"
        f"（不含税 ¥{_fmt_yuan(dv_rv.booked_cents)} 元）的红字作废草稿最终没发，作废申请已经取消了！"
        "客户在8月23日确认接口测试全部通过并签了正式验收单，8月24日已经按原合同全额把含税货款打到咱们基本户了。"
        "所以这笔订单完全有效，正常确认为Q3营业收入，千万不要按草稿箱里的废稿去扣减收入！\n\n"
        f"谢谢，\n{sc['sales_emp']}\n"
    )

    # 92 realistic daily office noise emails (strictly zero keyword collisions!)
    noise_templates = [
        (
            "周报汇总：产品研发部第{wk}周工作进展",
            "本周完成核心任务：\n1. 优化数据看板导出接口，内存占用下降 22%；\n2. 修复移动端表格横向滚动对齐问题；\n"
            "3. 下周计划推进 v3.{minor} 灰度发布，请测试组提前准备回归用例。",
        ),
        (
            "行政通知：本周{dow}下午茶点心及工位空调滤网清洗安排",
            "各位同事好：\n物业将于本周{dow} 14:30-16:00 对办公区新风和空调滤网进行例行清洗，届时南区风口会有轻微声响。\n"
            "另外下午茶为大家准备了低糖酸奶杯和现烤蛋挞，15:30 在茶水间自取，请勿浪费。",
        ),
        (
            "IT安全提醒：公司VPN证书续期及密码定期更换通知",
            "全体员工：\n办公内网 VPN 根证书将于下月例行更新，请各位在周五下班前打开客户端点击“检查更新”完成自动同步。\n"
            "同时请避免在多平台复用同一密码，如登录遇到异常请联系 IT 桌面支持工单 #{tkt}。",
        ),
        (
            "HR通知：2026年{m}月考勤确认与年假余额查询提示",
            "大家好：\n{m}月考勤打卡记录已在人事系统生成，请有外勤、调休或忘打卡记录的同学于本月最后两个工作日前提交补签。\n"
            "年度体检预约通道仍在开放中，尚未预约的同事请尽快在公众号选择就近门店。",
        ),
        (
            "Re: 会议室投影仪转接头借用归还提醒",
            "麻烦昨天下午在3号会议室开评审会的同学看下包里有没有顺手带走 Type-C 转 HDMI 转接头，"
            "刚才客户演示前找了一圈没见到，借完记得放回前台收纳篮里哈，多谢！",
        ),
        (
            "市场部周讯：行业沙龙报名情况与公众号推文排期",
            "同步下本月市场活动进度：\n1. 线上技术直播目前累计报名 {cnt} 人，讲师 PPT 已定稿；\n"
            "2. 公众号下周二推文主题为《中小企业数据中台轻量化实践》，欢迎研发同学提供案例截图。",
        ),
        (
            "客户支持日报：工单 #{tkt} 常规咨询已闭环",
            "今日收到客户常规使用咨询 {cnt2} 起，主要集中在账号权限配置与报表字段导出格式，均已在 2 小时内回复解决。\n"
            "无重大线上故障或投诉升级。",
        ),
        (
            "物业大厦通知：地下车库B2层划线施工绕行提示",
            "尊敬的租户：\n本周末（周六 08:00 至周日 18:00）大厦地下车库 B2 层东区将进行地面标线翻新施工，"
            "请驾车员工按现场引导停放至 B3 层或西区车位，不便之处敬请谅解。",
        ),
        (
            "Re: 新同事入职迎新聚餐地点投票",
            "目前大家投票最多的是大厦对面二楼的江南菜馆（{cnt2} 票），其次是旁边的粤式打边炉。"
            "如果没有忌口意见，我今晚下班前就打电话订一个 12 人大包间，时间定在周四晚上 18:30。",
        ),
        (
            "【广告推广】秋季企业定制伴手礼与团建拓展方案优惠",
            "您好！专注企业定制礼盒八年，中秋国庆档期现推出保温杯、机械键盘及帆布包组合套装，"
            "满 50 套享免费烫金印 logo 服务。如需样品册欢迎随时回复本邮件。",
        ),
        (
            "Re: 测试环境数据库例行快照清理通知",
            "今晚 22:00 运维脚本将自动清理测试环境 30 天以前的临时快照，生产环境不受任何影响。"
            "如有需要长期保留的压测数据，请提前导出至个人临时目录。",
        ),
        (
            "行政小贴士：台风季雨伞借用与快递代收架整理",
            "前台雨伞架新补充了 10 把折叠伞供大家应急借用，用完请及时归还。"
            "另外货架上超过两周未领取的个人包裹较多，请大家经过前台时顺手取走。",
        ),
    ]

    noise_emails: list[str] = []
    dows = ["周二", "周三", "周四", "周五"]
    for i in range(92):
        month = r.choice([7, 8, 9])
        day = r.randint(1, 28)
        hh = r.randint(9, 19)
        mm = r.randint(0, 59)
        ss = r.randint(0, 59)
        sender = r.choice(EMPLOYEES)
        rec = r.choice([e for e in EMPLOYEES if e != sender])
        subj_tpl, body_tpl = noise_templates[i % len(noise_templates)]
        fmt = {
            "wk": 27 + (i % 13),
            "minor": 1 + (i % 9),
            "dow": dows[i % len(dows)],
            "tkt": 4100 + i * 7 + (sc["seed"] % 5),
            "m": month,
            "cnt": 120 + (i * 13) % 240,
            "cnt2": 3 + (i % 9),
        }
        subj = subj_tpl.format(**fmt)
        body = body_tpl.format(**fmt)
        eml = (
            f"From: {sender} <staff{i % 12:02d}@xingyao-tech.example>\n"
            f"To: {rec} <team@xingyao-tech.example>\n"
            f"Date: 2026-{month:02d}-{day:02d} {hh:02d}:{mm:02d}:{ss:02d} +0800\n"
            f"Subject: {subj}\n\n"
            f"{body}\n\n"
            f"—— {sender}\n"
        )
        noise_emails.append(eml)

    all_emails = noise_emails + [sig_deposit, sig_missing_bank, sig_cancel_void]
    r.shuffle(all_emails)
    for idx, content in enumerate(all_emails, start=1):
        write(edir / f"mail_{idx:03d}.txt", content)


# ---------------------------------------------------------------- Public render entrypoint

def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    sc = build_scenario(seed)
    _write_intern_workbook(workdir, sc)
    _write_contracts(workdir, sc)
    _write_bank_csvs(workdir, sc)
    _write_bank_receipts(workdir, sc)
    _write_vouchers_and_memos(workdir, sc)
    _write_historical_backup(workdir, sc)
    _write_emails(workdir, sc)
