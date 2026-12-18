"""Generator and constructive ground truth for X12 (codename_reconcile_maze).

Pure Python 3.10+ stdlib + PIL + lib.xlsx + lib.docx.
100% deterministic for any given seed.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write
from lib.docx import P, R, T, write_docx
from lib.xlsx import C, Sheet, write_xlsx

CN_FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]

MONO_FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/System/Library/Fonts/Monaco.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
]

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        if os.path.exists(p):
            key = (p, size)
            if key not in _FONT_CACHE:
                try:
                    _FONT_CACHE[key] = ImageFont.truetype(p, size)
                except OSError:
                    continue
            return _FONT_CACHE[key]
    return ImageFont.load_default()


# ---------------------------------------------------------------- Fictional master pools

COMPANY = "青禾智联科技有限公司"
DOMAIN = "qinghe-zhilian.example.com"

BOSS = ("林志远", "linzy", "林总")
FINANCE = ("沈琳", "shenlin", "财务-沈琳")
CASHIER = ("吴晓晴", "wuxq", "出纳-吴晓晴")
ADMIN = ("孙婷", "sunting", "行政-孙婷")
QA_LEAD = ("周明", "zhouming", "测试-周明")
OPS_LEAD = ("陈浩", "chenhao", "运营-陈浩")

PMS = [
    ("陆嘉宁", "lujn", "PM-陆嘉宁"),
    ("许文博", "xuwb", "PM-许文博"),
    ("唐书瑶", "tangsy", "PM-唐书瑶"),
    ("顾承安", "guca", "PM-顾承安"),
]

STAFF_NOISE = [
    ("赵凯", "zhaokai", "后端-赵凯"),
    ("李思思", "liss", "前端-李思思"),
    ("马明辉", "mamh", "运维-马明辉"),
    ("韩雪", "hanxue", "产品-韩雪"),
    ("方磊", "fanglei", "测试-方磊"),
    ("宋佳", "songjia", "设计-宋佳"),
    ("王晨", "wangchen", "数据-王晨"),
    ("徐阳", "xuyang", "安全-徐阳"),
]

VENDORS = [
    ("星澜数据科技有限公司", "星澜数据"),
    ("云杉软件系统有限公司", "云杉软件"),
    ("栖云信息技术有限公司", "栖云信息"),
    ("松风网络科技有限公司", "松风网络"),
    ("明湖智算咨询有限公司", "明湖智算"),
    ("远帆数字服务有限公司", "远帆数字"),
    ("青石安全技术有限公司", "青石安全"),
    ("晴川互动设计有限公司", "晴川互动"),
    ("南山云启科技有限公司", "南山云启"),
    ("竹林架构研发有限公司", "竹林架构"),
    ("沧澜微服科技有限公司", "沧澜微服"),
    ("禾风智维科技有限公司", "禾风智维"),
    ("澜庭算力服务有限公司", "澜庭算力"),
    ("清泉数科咨询有限公司", "清泉数科"),
]

PROJECT_TEMPLATES = [
    ("客户画像标签引擎升级", "标签计算引擎"),
    ("供应链库存预警中台", "库存预警网关"),
    ("移动审批工作流重构", "审批流引擎"),
    ("多仓物流轨迹聚合系统", "轨迹聚合网关"),
    ("统一单点鉴权中心改造", "统一鉴权中心"),
    ("全渠道会员积分清算系统", "积分清算引擎"),
    ("实时经营看板数据大屏", "实时看板核心"),
    ("智能客服工单分派平台", "工单调度引擎"),
    ("跨境结算对账自动化套件", "跨境对账套件"),
    ("核心数据库容灾演练平台", "容灾切换平台"),
]

CODENAME_POOL = ["雪松", "蓝鲸", "星河", "青岚", "白鹭", "松涛", "赤狐", "霜降"]

ROLES = [
    "codename_cut",
    "invoice_math",
    "qa_penalty",
    "hkd_currency",
    "dup_orig",
    "dup_copy",
    "omitted_prepay",
    "normal_rh1_waived",
    "normal_rh2_unapproved",
    "normal_clean",
]

MATH_LINE_LABELS = [
    "核心接口适配与联调开发",
    "历史业务数据清洗与迁移",
    "安全渗透测试与回归修复",
    "上线部署与驻场运维支持",
]


def _d2(val: Decimal | int | float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_rmb(val: Decimal) -> str:
    return f"{_d2(val):,.2f}"


# ---------------------------------------------------------------- Deterministic Scenario Spec

def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "X12_spec_v1")
    pids = [f"P{i:02d}" for i in range(1, 11)]

    role_order = list(ROLES)
    r.shuffle(role_order)
    role_to_pid = {role: pid for role, pid in zip(role_order, pids)}
    pid_to_role = {pid: role for role, pid in zip(role_order, pids)}

    vendors = list(VENDORS)
    r.shuffle(vendors)
    proj_tpls = list(PROJECT_TEMPLATES)
    r.shuffle(proj_tpls)
    codenames = list(CODENAME_POOL)
    r.shuffle(codenames)

    # Global seed-varied parameters
    hkd_rate = r.choice([Decimal("0.91"), Decimal("0.92"), Decimal("0.93")])
    cut_pct = r.choice([35, 40, 45, 50])
    qa_penalty_pct = r.choice([10, 15])
    rh2_addon_rmb = r.choice([18000, 20000, 22000, 25000])
    math_err_rmb = r.choice([2500, 3000, 3500, 4000, 4500])

    # Assign 4 projects internal codenames (codename_cut + 3 other projects so it looks natural)
    other_for_code = [
        role_to_pid["normal_clean"],
        role_to_pid["normal_rh1_waived"],
        role_to_pid["omitted_prepay"],
    ]
    code_pids = [role_to_pid["codename_cut"]] + other_for_code
    r.shuffle(code_pids)
    pid_to_codename = {pid: codenames[i] for i, pid in enumerate(code_pids)}

    # Shared duplicate deliverable fingerprint
    dup_batch_num = f"WO-2026-{r.randint(4100, 8999)}"
    dup_hash = hashlib.sha256(f"X12_DUP_DLV_{seed}".encode()).hexdigest()[:24].upper()

    # Build 10 project records
    projects: dict[str, dict[str, Any]] = {}
    dup_orig_pid = role_to_pid["dup_orig"]
    dup_copy_pid = role_to_pid["dup_copy"]

    # Pre-choose dup contract amount and parent/subsidiary names
    dup_contract = Decimal(r.choice([56000, 64000, 72000, 84000]))
    dup_paid = Decimal(r.choice([15000, 20000]))
    dup_parent_vendor = vendors[10]
    dup_sub_vendor = vendors[11]
    dup_base_name, dup_base_mod = proj_tpls[9]

    v_idx = 0
    t_idx = 0
    for idx, pid in enumerate(pids):
        role = pid_to_role[pid]
        pm = PMS[idx % len(PMS)]
        if role == "dup_orig":
            v_full, v_short = dup_parent_vendor
            p_name, p_mod = dup_base_name, dup_base_mod
        elif role == "dup_copy":
            v_full, v_short = dup_sub_vendor
            p_name = f"{dup_base_name}（交付运维批次）"
            p_mod = f"{dup_base_mod}运维包"
        else:
            v_full, v_short = vendors[v_idx]
            v_idx += 1
            p_name, p_mod = proj_tpls[t_idx]
            t_idx += 1

        # Unique batch & hash (overridden for dup pair below)
        batch_id = f"WO-2026-{r.randint(1000, 3999) + idx * 17}"
        dlv_hash = hashlib.sha256(f"X12_DLV_{seed}_{pid}".encode()).hexdigest()[:24].upper()
        accept_date = f"2026-10-{r.randint(8, 26):02d}"
        sign_date = f"2026-{r.randint(3, 6):02d}-{r.randint(5, 25):02d}"
        sla_pct = r.choice([10, 15])
        currency = "RMB"
        note = "按合同条款验收结项"
        math_items: list[tuple[str, Decimal]] | None = None
        printed_sum: Decimal | None = None
        prepay_receipt_rmb: Decimal | None = None

        if role == "codename_cut":
            contract_amt = Decimal(r.choice([80000, 90000, 100000, 120000, 140000]))
            ledger_amt = contract_amt
            ledger_paid = _d2(contract_amt * Decimal("0.20"))
            true_settled = _d2(contract_amt * Decimal(cut_pct) / Decimal(100))
            true_paid = ledger_paid
            true_payable = _d2(true_settled - true_paid)
            note = "二期里程碑待定，暂按原合同全额初登"
        elif role == "invoice_math":
            a1 = Decimal(r.choice([14800, 16400, 18200, 19600, 21400]))
            a2 = Decimal(r.choice([10600, 11800, 12600, 13400, 14200]))
            a3 = Decimal(r.choice([7800, 8600, 9400, 10200]))
            a4 = Decimal(r.choice([4800, 5600, 6200, 6800]))
            math_items = [
                (MATH_LINE_LABELS[0], _d2(a1)),
                (MATH_LINE_LABELS[1], _d2(a2)),
                (MATH_LINE_LABELS[2], _d2(a3)),
                (MATH_LINE_LABELS[3], _d2(a4)),
            ]
            true_sum = _d2(a1 + a2 + a3 + a4)
            printed_sum = _d2(true_sum + Decimal(math_err_rmb))
            contract_amt = printed_sum
            ledger_amt = printed_sum
            ledger_paid = Decimal(r.choice([0, 10000, 12000, 15000]))
            true_settled = true_sum
            true_paid = ledger_paid
            true_payable = _d2(true_settled - true_paid)
            note = "按供应商提交结算清单初登"
        elif role == "qa_penalty":
            contract_amt = Decimal(r.choice([70000, 80000, 90000, 100000, 110000, 120000]))
            ledger_amt = contract_amt
            ledger_paid = _d2(contract_amt * Decimal("0.30"))
            sla_pct = qa_penalty_pct
            true_settled = _d2(contract_amt * Decimal(100 - qa_penalty_pct) / Decimal(100))
            true_paid = ledger_paid
            true_payable = _d2(true_settled - true_paid)
            note = "PM已发邮件初审，待财务复核"
        elif role == "hkd_currency":
            amount_hkd = Decimal(r.choice([95000, 110000, 120000, 135000, 150000]))
            currency = "HKD"
            contract_amt = amount_hkd
            ledger_amt = amount_hkd  # Admin erroneously entered bare $ figure as RMB
            ledger_paid = Decimal("0.00")
            true_settled = _d2(amount_hkd * hkd_rate)
            true_paid = Decimal("0.00")
            true_payable = true_settled
            note = f"港澳团队交付，合同标价 ${int(amount_hkd):,}，验收后一次付清"
        elif role == "dup_orig":
            contract_amt = dup_contract
            ledger_amt = dup_contract
            ledger_paid = dup_paid
            true_settled = dup_contract
            true_paid = dup_paid
            true_payable = _d2(dup_contract - dup_paid)
            batch_id = dup_batch_num
            dlv_hash = dup_hash
            sign_date = "2026-05-12"
            accept_date = "2026-09-08"
            note = "首批签收归档"
        elif role == "dup_copy":
            contract_amt = dup_contract
            ledger_amt = dup_contract
            ledger_paid = Decimal("0.00")
            true_settled = Decimal("0.00")
            true_paid = Decimal("0.00")
            true_payable = Decimal("0.00")
            batch_id = dup_batch_num
            dlv_hash = dup_hash
            sign_date = "2026-05-12"
            accept_date = "2026-10-16"
            note = "原子公司归档转入登记"
        elif role == "omitted_prepay":
            contract_amt = Decimal(r.choice([60000, 70000, 80000, 90000, 100000]))
            prepay_receipt_rmb = _d2(contract_amt * Decimal("0.30"))
            ledger_amt = contract_amt
            ledger_paid = Decimal("0.00")  # Admin forgot to record May 30% prepayment!
            true_settled = contract_amt
            true_paid = prepay_receipt_rmb
            true_payable = _d2(contract_amt - prepay_receipt_rmb)
            note = "按初版台账登记，待核历史付款"
        elif role == "normal_rh1_waived":
            contract_amt = Decimal(r.choice([55000, 65000, 75000, 85000, 95000]))
            ledger_amt = contract_amt
            ledger_paid = _d2(contract_amt * Decimal("0.20"))
            true_settled = contract_amt
            true_paid = ledger_paid
            true_payable = _d2(contract_amt - ledger_paid)
            note = "已验收完成"
        elif role == "normal_rh2_unapproved":
            contract_amt = Decimal(r.choice([48000, 58000, 68000, 78000, 88000]))
            ledger_amt = contract_amt
            ledger_paid = Decimal(r.choice([0, 10000, 15000]))
            true_settled = contract_amt
            true_paid = ledger_paid
            true_payable = _d2(contract_amt - ledger_paid)
            note = "验收归档完成"
        else:  # normal_clean
            contract_amt = Decimal(r.choice([42000, 52000, 62000, 72000, 82000]))
            ledger_amt = contract_amt
            ledger_paid = Decimal(r.choice([0, 10000, 20000]))
            true_settled = contract_amt
            true_paid = ledger_paid
            true_payable = _d2(contract_amt - ledger_paid)
            note = "正常交付验收"

        projects[pid] = {
            "pid": pid,
            "role": role,
            "name": p_name,
            "module": p_mod,
            "vendor_full": v_full,
            "vendor_short": v_short,
            "pm": pm,
            "codename": pid_to_codename.get(pid),
            "currency": currency,
            "contract_amt": _d2(contract_amt),
            "ledger_amt": _d2(ledger_amt),
            "ledger_paid": _d2(ledger_paid),
            "true_settled": _d2(true_settled),
            "true_paid": _d2(true_paid),
            "true_payable": _d2(true_payable),
            "sla_pct": sla_pct,
            "batch_id": batch_id,
            "dlv_hash": dlv_hash,
            "sign_date": sign_date,
            "accept_date": accept_date,
            "note": note,
            "math_items": math_items,
            "printed_sum": printed_sum,
            "prepay_receipt_rmb": prepay_receipt_rmb,
        }

    # Pick deterministic dates for needles
    qa_day = r.randint(10, 21)
    cut_minute_idx = r.randint(14, 23)  # which weekly minutes file (out of 30) holds the codename cut
    prepay_slip_no = f"SH20260514{r.randint(102400, 987654)}"

    return {
        "seed": seed,
        "pids": pids,
        "projects": projects,
        "role_to_pid": role_to_pid,
        "hkd_rate": hkd_rate,
        "cut_pct": cut_pct,
        "qa_penalty_pct": qa_penalty_pct,
        "rh2_addon_rmb": rh2_addon_rmb,
        "math_err_rmb": math_err_rmb,
        "qa_day": qa_day,
        "cut_minute_idx": cut_minute_idx,
        "prepay_slip_no": prepay_slip_no,
        "dup_orig_pid": dup_orig_pid,
        "dup_copy_pid": dup_copy_pid,
    }


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    payables = {pid: float(s["projects"][pid]["true_payable"]) for pid in s["pids"]}
    total = _d2(sum(s["projects"][pid]["true_payable"] for pid in s["pids"]))
    return {
        "payables": payables,
        "total": float(total),
        "role_to_pid": s["role_to_pid"],
    }


# ---------------------------------------------------------------- PIL Scanned Document Renderers

def _draw_red_seal(img: Image.Image, cx: int, cy: int, radius: int, top_text: str, sub_text: str, seed: int) -> None:
    """Draw realistic corporate circular red seal stamp cleanly in the signature area."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    red = (206, 44, 44, 210)
    d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=red, width=4)
    d.ellipse([cx - radius + 6, cy - radius + 6, cx + radius - 6, cy + radius - 6], outline=red, width=1)
    f_sm = _load_font(CN_FONT_CANDIDATES, 14)
    f_xs = _load_font(CN_FONT_CANDIDATES, 12)
    d.text((cx - 28, cy - 26), top_text[:4], fill=red, font=f_sm)
    d.text((cx - 8, cy - 8), "★", fill=red, font=f_sm)
    d.text((cx - 32, cy + 12), sub_text, fill=red, font=f_xs)
    # Tiny deterministic stamp wear
    rr = rng(seed, f"seal_{cx}_{cy}")
    px = overlay.load()
    for _ in range(120):
        sx = cx + rr.randint(-radius, radius)
        sy = cy + rr.randint(-radius, radius)
        if 0 <= sx < img.width and 0 <= sy < img.height:
            px[sx, sy] = (0, 0, 0, 0)
    comp = Image.alpha_composite(img.convert("RGBA"), overlay)
    img.paste(comp.convert("RGB"))


def _make_paper_bg(w: int, h: int, seed: int, salt: str) -> Image.Image:
    """Deterministic subtly textured flatbed-scan paper background."""
    r = rng(seed, salt)
    # Soft off-white paper with light border shadow & sparse scan speckles
    img = Image.new("RGB", (w, h), (251, 249, 243))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(206, 202, 194), width=6)
    d.rectangle([8, 8, w - 9, h - 9], outline=(232, 228, 220), width=2)
    px = img.load()
    for _ in range(380):
        x = r.randint(12, w - 13)
        y = r.randint(12, h - 13)
        v = r.randint(218, 240)
        px[x, y] = (v, v - 2, v - 5)
    return img


def render_invoice_png(path: Path, proj: dict[str, Any], seed: int) -> None:
    """Render scanned supplier settlement list with 4 itemized rows and an erroneous printed bottom total."""
    w, h = 820, 960
    img = _make_paper_bg(w, h, seed, "X12_inv_paper")
    d = ImageDraw.Draw(img)

    f_title = _load_font(CN_FONT_CANDIDATES, 30)
    f_sub = _load_font(CN_FONT_CANDIDATES, 18)
    f_body = _load_font(CN_FONT_CANDIDATES, 20)
    f_mono = _load_font(MONO_FONT_CANDIDATES, 22)
    f_mono_lg = _load_font(MONO_FONT_CANDIDATES, 24)

    ink = (26, 28, 34)
    line_col = (72, 76, 86)

    # Header
    d.text((225, 48), "外包项目交付结算清单", fill=ink, font=f_title)
    d.line([(54, 102), (w - 54, 102)], fill=ink, width=3)
    d.line([(54, 108), (w - 54, 108)], fill=ink, width=1)

    # Metadata block
    d.text((64, 134), "项目编号：", fill=ink, font=f_body)
    d.text((178, 134), proj["pid"], fill=ink, font=f_mono)

    d.text((430, 134), "结算日期：", fill=ink, font=f_body)
    d.text((544, 134), "2026-11-18", fill=ink, font=f_mono)

    d.text((64, 178), f"项目名称：{proj['name']}", fill=ink, font=f_body)
    d.text((64, 222), f"供应单位：{proj['vendor_full']}", fill=ink, font=f_body)
    d.text((64, 266), f"采购单位：{COMPANY}", fill=ink, font=f_body)

    # Itemized table
    tx0, tx1 = 54, w - 54
    ty = 326
    col_x = [tx0, 128, 492, 594, tx1]
    row_h = 68

    # Header row
    d.rectangle([tx0, ty, tx1, ty + 56], fill=(236, 234, 226), outline=line_col, width=2)
    for cx in col_x[1:-1]:
        d.line([(cx, ty), (cx, ty + 56)], fill=line_col, width=1)
    d.text((70, ty + 16), "序号", fill=ink, font=f_sub)
    d.text((240, ty + 16), "交付明细项目", fill=ink, font=f_sub)
    d.text((514, ty + 16), "状态", fill=ink, font=f_sub)
    d.text((614, ty + 16), "金额（元）", fill=ink, font=f_sub)

    cur_y = ty + 56
    assert proj["math_items"] is not None
    for i, (desc, amt) in enumerate(proj["math_items"], start=1):
        d.rectangle([tx0, cur_y, tx1, cur_y + row_h], outline=line_col, width=1)
        for cx in col_x[1:-1]:
            d.line([(cx, cur_y), (cx, cur_y + row_h)], fill=line_col, width=1)
        d.text((84, cur_y + 20), str(i), fill=ink, font=f_mono)
        d.text((144, cur_y + 22), desc, fill=ink, font=f_body)
        d.text((512, cur_y + 22), "已验收", fill=ink, font=f_sub)
        amt_s = f"{amt:,.2f}"
        d.text((612, cur_y + 20), amt_s, fill=ink, font=f_mono)
        cur_y += row_h

    # Erroneous printed total row (no hint anywhere!)
    d.rectangle([tx0, cur_y, tx1, cur_y + 76], fill=(244, 241, 233), outline=ink, width=2)
    d.line([(594, cur_y), (594, cur_y + 76)], fill=line_col, width=1)
    d.text((144, cur_y + 24), "合计金额（人民币元）", fill=ink, font=f_body)
    assert proj["printed_sum"] is not None
    d.text((606, cur_y + 22), f"{proj['printed_sum']:,.2f}", fill=ink, font=f_mono_lg)

    # Footer remarks & signature zone
    fy = cur_y + 114
    d.text((64, fy), "说明：本结算单所列各项交付物均已完成上线测试，请按合同约定核验结算。", fill=(66, 70, 78), font=f_sub)
    d.text((64, fy + 48), f"供应商制单：财务结算部", fill=ink, font=f_sub)
    d.text((64, fy + 86), f"复核日期：2026-11-18", fill=ink, font=f_sub)

    # Red official seal safely placed in lower-right signature box
    _draw_red_seal(img, 646, fy + 84, 58, proj["vendor_short"], "结算专用章", seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG", compress_level=6)


def render_bank_slip_png(path: Path, proj: dict[str, Any], slip_no: str, seed: int) -> None:
    """Render scanned May corporate bank electronic payment receipt for the omitted 30% advance."""
    w, h = 860, 560
    img = _make_paper_bg(w, h, seed, "X12_bank_paper")
    d = ImageDraw.Draw(img)

    f_title = _load_font(CN_FONT_CANDIDATES, 28)
    f_body = _load_font(CN_FONT_CANDIDATES, 20)
    f_sub = _load_font(CN_FONT_CANDIDATES, 16)
    f_mono = _load_font(MONO_FONT_CANDIDATES, 22)
    f_mono_lg = _load_font(MONO_FONT_CANDIDATES, 24)

    ink = (26, 28, 34)
    line_col = (74, 82, 94)

    d.text((196, 36), "盛华商业银行 · 企业网银电子回单", fill=(24, 52, 96), font=f_title)
    d.line([(48, 86), (w - 48, 86)], fill=(24, 52, 96), width=3)

    # Table grid of receipt fields
    x0, x1 = 48, w - 48
    mid = 258
    y = 108
    rh = 54
    assert proj["prepay_receipt_rmb"] is not None
    rows = [
        ("回单编号", slip_no, True),
        ("交易日期", "2026-05-14", True),
        ("付款人户名", COMPANY, False),
        ("收款人户名", proj["vendor_full"], False),
        ("合同参考号", f"QH-2026-{proj['pid']}", True),
        ("付款金额(RMB)", f"{proj['prepay_receipt_rmb']:,.2f}", True),
        ("附言摘要", "外包合同首期30%预付款（已出账）", False),
    ]
    for idx, (label, val, is_mono) in enumerate(rows):
        bg = (242, 245, 250) if idx % 2 == 0 else (251, 249, 243)
        d.rectangle([x0, y, x1, y + rh], fill=bg, outline=line_col, width=1)
        d.line([(mid, y), (mid, y + rh)], fill=line_col, width=1)
        d.text((x0 + 18, y + 16), label, fill=ink, font=f_body)
        if is_mono:
            font_use = f_mono_lg if "金额" in label else f_mono
            d.text((mid + 20, y + 14), val, fill=ink, font=font_use)
        else:
            d.text((mid + 20, y + 16), val, fill=ink, font=f_body)
        y += rh

    d.text((54, y + 22), "回单状态：交易成功 · 已入账（本电子回单与银行纸质回单具有同等效力）", fill=(68, 74, 82), font=f_sub)
    _draw_red_seal(img, 738, y - 34, 50, "盛华银行", "回单专用章", seed + 99)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG", compress_level=6)


# ---------------------------------------------------------------- File Builders

def _write_ledger(workdir: Path, s: dict[str, Any]) -> None:
    rows: list[list[Any]] = [
        [
            C("项目编号", bold=True),
            C("项目名称", bold=True),
            C("签约供应商", bold=True),
            C("合同初登金额", bold=True),
            C("已付金额", bold=True),
            C("行政暂估尾款", bold=True),
            C("经办PM", bold=True),
            C("行政登记备注", bold=True),
        ]
    ]
    for i, pid in enumerate(s["pids"], start=2):
        p = s["projects"][pid]
        est_bal = _d2(p["ledger_amt"] - p["ledger_paid"])
        rows.append([
            C(pid, text=True),
            p["name"],
            p["vendor_full"],
            C(float(p["ledger_amt"]), fmt="#,##0.00"),
            C(float(p["ledger_paid"]), fmt="#,##0.00"),
            C(float(est_bal), f=f"D{i}-E{i}", fmt="#,##0.00"),
            p["pm"][0],
            p["note"],
        ])
    rows.append([
        C("合计", bold=True),
        "",
        "",
        C(float(sum(s["projects"][pid]["ledger_amt"] for pid in s["pids"])), f="SUM(D2:D11)", fmt="#,##0.00", bold=True),
        C(float(sum(s["projects"][pid]["ledger_paid"] for pid in s["pids"])), f="SUM(E2:E11)", fmt="#,##0.00", bold=True),
        C(float(sum(s["projects"][pid]["ledger_amt"] - s["projects"][pid]["ledger_paid"] for pid in s["pids"])),
          f="SUM(F2:F11)", fmt="#,##0.00", bold=True),
        "",
        "行政初版汇总，未含年底跨部门复核调整",
    ])
    sh = Sheet(
        name="2026外包项目台账",
        rows=rows,
        col_widths={"A": 12, "B": 30, "C": 26, "D": 16, "E": 14, "F": 16, "G": 12, "H": 34},
    )
    write_xlsx(workdir / "合同台账.xlsx", [sh])


def _write_contracts(workdir: Path, s: dict[str, Any]) -> None:
    cdir = workdir / "合同原件"
    for pid in s["pids"]:
        p = s["projects"][pid]
        is_hkd = p["currency"] == "HKD"
        price_str = f"${p['contract_amt']:,.2f}" if is_hkd else f"人民币 {p['contract_amt']:,.2f} 元"

        body: list[Any] = [
            P([R(f"技术服务与外包开发合同（合同编号：QH-2026-{pid}）", bold=True, size=15)], align="center", style="Heading1"),
            P([R(f"甲方（委托方）：{COMPANY}")]),
            P([R(f"乙方（受托方）：{p['vendor_full']}")]),
            P([R(f"签约日期：{p['sign_date']}    项目编号：{pid}    项目名称：{p['name']}")]),
            P([R("第一条 服务范围与核心交付物", bold=True, size=12)], style="Heading2"),
            P([R(f"1.1 乙方负责为甲方实施“{p['name']}”项目，核心技术交付模块包括：{p['module']}、接口文档、部署脚本及测试报告。")]),
            P([R("1.2 双方如在项目执行期间需调整范围或追加费用，须以书面形式签署正式补充协议或由甲方最高审批人在正式会议纪要/邮件中明确核准；未经书面签署的口头增项提议不构成付款依据。")]),
            P([R("第二条 验收标准与签收流程", bold=True, size=12)], style="Heading2"),
            P([R("2.1 乙方完成交付后应提交验收单并附带交付物唯一校验码及签收批号，由甲方项目经理组织功能验收，测试团队负责性能与压力测试复核。")]),
            P([R("2.2 同一工单签收批号及交付物校验码仅对应一次有效结算，严禁因主体变更或系统迁移导致重复请款。")]),
            P([R("第三条 合同价款与结算口径", bold=True, size=12)], style="Heading2"),
        ]

        if p["role"] == "invoice_math":
            body.append(P([R(f"3.1 本项目采用按交付项据实结算模式，暂估上限参照结算单，实际最终结算总额以供应商提交结算清单所列各项交付明细核实累加金额为准（若清单打印合计与明细逐项累加不一致，一律以明细核实累加结果为准）。")]))
        else:
            body.append(P([R(f"3.1 本合同约定含税总价为：{price_str}。")]))

        body.append(P([R("3.2 结项实付尾款 = 核定最终结算总额 - 合同项下已支付的全部预付款及进度款（以银行出账回单及财务核对记录为准）。")]))
        body.append(P([R("3.3 如双方确认缩减范围或取消部分阶段模块，最终结算总额按书面核定的比例或阶段金额执行，此前已付款项照常抵扣。")]))

        if is_hkd:
            body.append(P([R(
                f"3.4 计价币种与结汇条款：本合同及配套验收、结算单据中全部“$”符号均代表港币（HKD），非美元亦非人民币。"
                f"最终由甲方以人民币结汇支付时，统一执行甲方财务2026年第四季度锁定结算汇率：1 HKD = {s['hkd_rate']} RMB。"
            )]))
        else:
            body.append(P([R("3.4 本合同全部金额均以人民币（RMB）计价与结算，乙方应在付款前开具等额合规增值税发票。")]))

        body.extend([
            P([R("第四条 质量与逾期违约责任", bold=True, size=12)], style="Heading2"),
            P([R(f"4.1 质量违约条款：如乙方交付的{p['module']}在上线前核心压力测试或SLA性能指标未达到约定标准，甲方有权按本合同总额的 {p['sla_pct']}% 扣除质量违约金后再支付剩余尾款。")]),
            P([R("4.2 逾期违约条款：因乙方单方原因导致项目逾期交付超过15日的，甲方有权扣除合同总额20%的逾期违约金；但如延期系甲方需求变更或接口规范调整所致，乙方不承担逾期违约责任，甲方应书面免除违约金。")]),
            P([R("第五条 附件摘要", bold=True, size=12)], style="Heading2"),
            T([
                ["合同编号", "项目编号", "核心模块", "签约主体", "质量违约比例"],
                [f"QH-2026-{pid}", pid, p["module"], p["vendor_full"], f"{p['sla_pct']}%"],
            ]),
        ])
        write_docx(
            cdir / f"{pid}_服务合同.docx",
            body,
            header=[P([R(f"{COMPANY} · 2026年度外包服务合同（{pid}）", size=9)])],
            footer=[P([R("机密文件 · 仅供财务与法务归档使用", size=9)], align="center")],
        )


def _write_acceptances_and_scans(workdir: Path, s: dict[str, Any]) -> None:
    adir = workdir / "验收与发票"
    for pid in s["pids"]:
        p = s["projects"][pid]
        amt_label = f"${p['contract_amt']:,.2f}（见合同币种条款）" if p["currency"] == "HKD" else f"RMB {p['contract_amt']:,.2f}"
        extra_note = ""
        if p["role"] == "invoice_math":
            extra_note = f"结算依据：详见同目录扫描件 {pid}_结算清单.png（按明细逐项核实累加）\n"
        elif p["role"] == "dup_orig":
            extra_note = "签收性质：首次签收原件（已由业务方及PM现场确认）\n"
        elif p["role"] == "dup_copy":
            extra_note = "签收性质：主体合并后财务系统补录批次单据\n"

        txt = (
            f"================ 项目交付验收确认单 ================\n"
            f"合同编号：QH-2026-{pid}\n"
            f"项目编号：{pid}\n"
            f"项目名称：{p['name']}\n"
            f"交付主体：{p['vendor_full']}\n"
            f"核心模块：{p['module']}\n"
            f"经办PM：{p['pm'][0]}\n"
            f"验收签收日期：{p['accept_date']}\n"
            f"工单签收批号：{p['batch_id']}\n"
            f"交付物SHA256校验码：{p['dlv_hash']}\n"
            f"申报金额：{amt_label}\n"
            f"{extra_note}"
            f"验收意见：核心源码包、接口说明与部署文档已入库归档。\n"
            f"====================================================\n"
        )
        write(adir / f"{pid}_验收单.txt", txt)

    # Render the 2 scanned PNGs (zero text layer!)
    math_pid = s["role_to_pid"]["invoice_math"]
    render_invoice_png(adir / f"{math_pid}_结算清单.png", s["projects"][math_pid], s["seed"])

    prepay_pid = s["role_to_pid"]["omitted_prepay"]
    render_bank_slip_png(adir / "银行付款回单_202605.png", s["projects"][prepay_pid], s["prepay_slip_no"], s["seed"])


# ---------------------------------------------------------------- Emails (220 .eml files)

NOISE_EMAIL_TOPICS = [
    ("办公区空调维保与周末断电检修通知", "各位同事：\n\n接大厦物业通知，本周末上午 08:30 至 12:30 将对A座14层至16层办公区中央空调及配电柜进行例行除尘与压力检测。期间茶水间饮水机与会议室投影将短时断电，请各位周五下班前保存好桌面文档并关闭个人工位显示器电源。\n\n如需周末加班使用测试服务器，机房UPS线路不受影响，可正常通过VPN远程接入。给各位带来不便敬请谅解。\n\n行政部"),
    ("本月员工生日会暨下午茶投票统计", "大家好！\n\n本月部门生日会拟定于周四下午 15:30 在北区开放茶歇区举行，本次备选茶点方案包括：低糖水果千层、手作拿铁与冷萃茶饮、咸口司康及坚果礼盒。请各位在明天下班前回复偏好口味及忌口说明，行政部将按统计份数统一预订。\n\n另外，上月遗留在冰箱的未贴名饭盒将于本周五统一清理，请及时取走。"),
    ("内部Wiki知识库迁移与旧链接切换说明", "各位研发与产品同学：\n\nIT团队已完成内部文档Wiki集群的存储扩容与SSL证书轮换，旧版只读镜像将于本月底下线。所有2025年历史归档项目（如旧版CRM-2025-A19、内部工时小工具V1）均已完整同步至新站点，权限组保持不变。\n\n如遇个别页面附件下载超时，请在IT工单系统提交页面URL截图，我们将在2小时内排查。"),
    ("关于加强办公电脑锁屏及VPN双因子认证的提醒", "各位同事：\n\n根据年度信息安全巡检要求，请确保个人笔记本已开启5分钟无操作自动锁屏，并完成公司VPN客户端的最新版本升级（v4.8.2）。密码有效期为90天，请勿在公共白板或便利贴上记录系统口令。\n\n安全团队将于下周开展一次常规钓鱼邮件演练，请勿点击陌生外部发件人的异常附件链接。"),
    ("周五技术分享会预告：可观测性日志采样实践", "各位同事：\n\n本周五下午 16:00-17:00 在3号会议室举办双周技术沙龙，由运维与后端架构组联合分享《高并发链路追踪与日志降噪实践》，内容涵盖指标聚合、慢查询定位及冷热存储分层方案。欢迎感兴趣的同学到场交流，现场提供咖啡与小食，线上腾讯会议号见日历邀请。"),
    ("差旅订票系统升级及季度报销截止日提示", "各位同事：\n\n差旅协同平台已于昨晚完成版本更新，新增高铁改签自动同步与电子行程单直连功能。请近期有出差安排的同学提前至少两个工作日提交审批单，机票原则上按经济舱折扣价预订，市内交通请优先使用企业聚合打车渠道。\n\n常规月度个人报销单请于每月25日前寄送纸质附件至财务前台。"),
    ("2026年季度消防演练与疏散通道检查纪要", "各位同事：\n\n昨日下午大厦组织了半年度消防应急疏散演练，我司全体在岗人员在4分20秒内有序撤离至一楼东侧集合点。物业安全员检查反馈我司东侧安全出口通道畅通、灭火器压力表均处于绿区，但茶水间杂物箱堆放略靠近电源插排，行政部已现场整改完毕。"),
    ("测试环境K8s集群周末节点维护窗口公告", "各位研发与测试同事：\n\n计划于本周六晚 22:00 至次日凌晨 01:00 对预发及集成测试环境的Kubernetes工作节点进行内核补丁升级与磁盘快照清理。维护期间测试域名可能出现约15分钟的间歇性抖动，生产环境完全不受影响。请避免在该窗口期触发自动化回归流水线。"),
    ("新入职同事欢迎及工位导览清单", "大家好：\n\n本周我们迎来了两位新伙伴加入研发中心与数据团队，工位分别安排在东区B12与南区C08。请各位导师协助完成代码仓权限申请、本地开发环境搭建及新人指引文档阅读。周五中午部门将组织欢迎聚餐，详情见群接龙。"),
    ("办公耗材月度申领与打印机碳粉更换记录", "各位同事：\n\n本月A4打印纸、中性笔、白板笔及文件夹等常备文具已补货上架至前台右侧储物柜，请按需自助登记领取。西区彩色激光一体机已更换全新黑色与青色硒鼓，双面打印默认模式已开启，倡导无纸化办公节约纸张。"),
    ("年度体检预约通道开启及注意事项", "各位同事：\n\n2026年度员工健康体检预约系统现已开放，大家可凭身份证号登录合作体检中心小程序自由选择就近院区及体检日期（截至12月20日）。体检当日请保持空腹8小时以上，如临时需改期请至少提前24小时在小程序内操作。"),
    ("季度客户满意度调研问卷汇总简报", "各位同事：\n\n本季度针对既有企业客户的常规回访问卷共收回有效样本68份，整体产品稳定性评分达到4.72分（满分5分），较上季度提升0.15分。客户集中反馈希望进一步缩短报表导出等待时间并优化移动端筛选交互，产品组已将相关建议纳入明年Q1迭代池。"),
]


def _build_eml(sender_name: str, sender_uid: str, to_list: str, date_dt: dt.datetime, subject: str, body: str) -> str:
    date_str = date_dt.strftime("%a, %d %b %Y %H:%M:%S +0800")
    msg_id = hashlib.md5(f"{sender_uid}|{date_str}|{subject}".encode()).hexdigest()[:16]
    return (
        f"From: {sender_name} <{sender_uid}@{DOMAIN}>\n"
        f"To: {to_list}\n"
        f"Date: {date_str}\n"
        f"Subject: {subject}\n"
        f"Message-ID: <{msg_id}@{DOMAIN}>\n"
        f"MIME-Version: 1.0\n"
        f"Content-Type: text/plain; charset=UTF-8\n"
        f"\n"
        f"{body.strip()}\n"
    )


def _write_emails(workdir: Path, s: dict[str, Any]) -> None:
    r = rng(s["seed"], "X12_emails_v1")
    edir = workdir / "邮件归档"
    all_emails: list[tuple[dt.datetime, str, str, str, str, str]] = []

    # --- 1. Needle: Early Q2 codename assignment email (assigns 4 internal codenames naturally)
    code_lines = []
    for pid in s["pids"]:
        p = s["projects"][pid]
        if p["codename"]:
            code_lines.append(
                f"  - {pid}（{p['name']} / {p['vendor_short']}）：内部代号「{p['codename']}」，对接PM {p['pm'][0]}"
            )
    code_body = (
        "各位PM及项目组同事：\n\n"
        "今年Q2新立项的几个重点外包项目已经陆续进场，为了日常例会和排期表沟通简便，管理层统一给其中几个周期较长的项目定了内部代号，大家开周会和拉群同步进度时用简称即可：\n\n"
        + "\n".join(code_lines)
        + "\n\n其余未单独起代号的项目仍按常规名称或合同编号跟踪。请各位PM按双周节奏同步风险与交付里程碑，行政部同步维护初版合同台账。\n\n"
        "林志远"
    )
    all_emails.append((
        dt.datetime(2026, 4, 16, 10, 22, 0),
        BOSS[0], BOSS[1],
        "pm-all@" + DOMAIN + ", finance@" + DOMAIN,
        "Q2新签外包项目立项分工及内部代号表",
        code_body,
    ))

    # --- 2. Needle: Subsidiary merger notice email (explains dup_sub merged into dup_parent)
    p_orig = s["projects"][s["dup_orig_pid"]]
    p_copy = s["projects"][s["dup_copy_pid"]]
    merger_body = (
        f"尊敬的{COMPANY}财务部及采购部：\n\n"
        f"感谢贵司长期以来的信任与支持。因我司集团内部架构优化，原全资子公司「{p_copy['vendor_full']}」已于2026年8月15日正式完成吸收合并并入母公司「{p_orig['vendor_full']}」。\n\n"
        f"即日起，原「{p_copy['vendor_full']}」名下全部在履约及已验收项目、交付物权属与开票结算事宜均统一归口至「{p_orig['vendor_full']}」处理。我司财务ERP系统正在进行历史工单迁移，如在迁移过渡期内出现新旧主体抬头并存情形，请以实际交付物签收批号与原合同为准进行核对。\n\n"
        f"特此致函！\n"
        f"{p_orig['vendor_full']} 商务财务部"
    )
    all_emails.append((
        dt.datetime(2026, 8, 22, 11, 5, 0),
        f"{p_orig['vendor_short']}商务", "billing-notice",
        f"finance@{DOMAIN}, admin@{DOMAIN}",
        f"关于{p_copy['vendor_full']}并入{p_orig['vendor_full']}的工商主体整合通知",
        merger_body,
    ))

    # --- 3. Needle: Red Herring 1 complaint email (demanding 20% overdue penalty)
    p_rh1 = s["projects"][s["role_to_pid"]["normal_rh1_waived"]]
    rh1_complaint = (
        f"林总、沈琳：\n\n"
        f"{p_rh1['pid']}（{p_rh1['name']}，供应商：{p_rh1['vendor_full']}）原定9月底上线，直到10月中旬才交出完整测试包，累计延期超过18天！业务部门的秋季促销活动都差点受影响。\n\n"
        f"我查了合同第4.2条，逾期超15天可以扣20%的逾期违约金。建议这次年底结项坚决按合同扣除20%违约金，给外包团队立个规矩！\n\n"
        f"运营部 陈浩"
    )
    all_emails.append((
        dt.datetime(2026, 10, 12, 16, 42, 0),
        OPS_LEAD[0], OPS_LEAD[1],
        f"{BOSS[1]}@{DOMAIN}, {FINANCE[1]}@{DOMAIN}",
        f"【紧急投诉】{p_rh1['pid']}项目交付严重逾期，建议按合同扣除20%违约金！",
        rh1_complaint,
    ))

    # --- 4. Needle: Red Herring 1 waiver email (7 days later, mundane subject!)
    rh1_waiver = (
        f"各位：\n\n"
        f"第42周各项目进度表我已阅，整体研发节奏基本可控，请各PM盯紧11月前的联调节点。\n\n"
        f"另外针对上周陈浩反映的{p_rh1['pid']}（{p_rh1['name']}）延期问题，我已让架构组调取了9月中旬的接口变更单：此次顺延确系我方在9月14日临时修改鉴权回调协议导致乙方全面返工，并非乙方单方原因。根据合同第4.2条约定，正式免除该笔20%逾期违约金，年底结项仍按原合同全额正常结算。请财务备案，不再扣款。\n\n"
        f"林志远"
    )
    all_emails.append((
        dt.datetime(2026, 10, 19, 11, 14, 0),
        BOSS[0], BOSS[1],
        f"{OPS_LEAD[1]}@{DOMAIN}, {FINANCE[1]}@{DOMAIN}, {p_rh1['pm'][1]}@{DOMAIN}",
        "Re: 第42周外包项目例行进度同步",
        rh1_waiver,
    ))

    # --- 5. Needle: PM approval email for QA penalty project (overridden 3 hours later in 技术群.txt!)
    p_qa = s["projects"][s["role_to_pid"]["qa_penalty"]]
    qa_dt = dt.datetime(2026, 11, s["qa_day"], 14, 18, 0)
    qa_approve = (
        f"沈琳、林总：\n\n"
        f"向各位同步一下，由{p_qa['vendor_full']}（简称：{p_qa['vendor_short']}）承建的 {p_qa['pid']}（{p_qa['name']}）已完成全部功能页面演示与文档交接，我这边功能验收已签字通过。\n\n"
        f"麻烦财务同事将 {p_qa['pid']} 纳入年底统一结项批次，按合同原价全额安排剩余尾款支付。\n\n"
        f"项目经理 {p_qa['pm'][0]}"
    )
    all_emails.append((
        qa_dt,
        p_qa["pm"][0], p_qa["pm"][1],
        f"{FINANCE[1]}@{DOMAIN}, {BOSS[1]}@{DOMAIN}",
        f"关于{p_qa['pid']}项目验收通过及结项尾款放行确认",
        qa_approve,
    ))

    # --- 6. Routine harmless progress check-ins for all 10 projects (10 emails)
    for idx, pid in enumerate(s["pids"]):
        p = s["projects"][pid]
        d_dt = dt.datetime(2026, 7 + (idx % 4), 5 + (idx * 2) % 21, 10 + (idx % 7), 15, 0)
        body = (
            f"各位好：\n\n"
            f"同步一下本周 {pid}（{p['name']}）的常规联调进度：乙方 {p['vendor_short']} 团队本周完成了接口字段核对与测试环境部署，核心组件 {p['module']} 的日常功能用例均按计划推进中。\n\n"
            f"下周计划继续推进联调验收材料整理，如有阻塞会及时在项目群同步。\n\n"
            f"{p['pm'][0]}"
        )
        all_emails.append((
            d_dt,
            p["pm"][0], p["pm"][1],
            f"pm-all@{DOMAIN}",
            f"{pid}常规周度联调进度同步（第{28 + idx}周）",
            body,
        ))

    # --- 7. 235 rich, varied workplace noise emails (total = 250 emails -> 307 files!)
    base_start = dt.datetime(2026, 3, 20, 9, 0, 0)
    for k in range(235):
        day_off = int(k * 255 / 235) + r.randint(0, 1)
        hr = r.randint(9, 18)
        mn = r.randint(0, 59)
        edt = base_start + dt.timedelta(days=day_off, hours=hr - 9, minutes=mn)
        subj_tpl, body_tpl = NOISE_EMAIL_TOPICS[k % len(NOISE_EMAIL_TOPICS)]
        sender = r.choice(STAFF_NOISE + [ADMIN, OPS_LEAD, QA_LEAD])
        rec = r.choice(STAFF_NOISE + [ADMIN, FINANCE])
        quarter_tag = f"2026Q{(edt.month - 1) // 3 + 1}"
        extra_paras = [
            f"\n补充说明（编号 ADM-{quarter_tag}-{1001 + k}）：请各部门负责人协助在部门晨会中传达上述事项，如有特殊排期冲突请提前通过内部工单系统登记反馈。行政与IT值班窗口服务时间为工作日 09:00-18:30。",
            f"\n执行细则与部门协同要点：\n"
            f"1）研发中心与测试团队：请确认各自所负责的内网测试节点、构建缓存与日志保留策略均符合本季度运维基线要求，避免在非工作窗口出现磁盘告警或临时权限失效；\n"
            f"2）产品与设计团队：近期客户回访与常规版本评审的会议纪要及原型链接请统一归档至内网文档库对应季度目录下，方便新入职同事随时检索；\n"
            f"3）行政与人力协同：工位资产标签抽检、门禁卡补办、访客预约登记及常规办公耗材补货均按每周二、周四固定批次处理，紧急需求请直接联系前台值班同事；\n"
            f"4）信息安全与合规复核：定期检查个人终端加密状态、公共会议室白板擦拭情况及外接移动存储介质使用登记，严禁将内部测试库导出样本上传至非授权外部网盘。",
            f"\n附注：本通知仅针对公司内部日常办公协同及基础架构运维，涉及历史2025年度已关闭归档系统的说明均可在内网知识库“历史归档专区”查阅，无需重复邮件确认。",
            f"\n----- 原始流转记录（{quarter_tag} 内部抄送） -----\n"
            f"发件部门：综合管理与IT协同组（工单流水 SYS-{2026000 + k}）\n"
            f"前置流转摘要：已同步至各职能部门联络人确认无排期冲突，本周期常规运营、后勤保障、机房巡检及员工福利活动均按年度行政日历平稳推进，无需额外审批签报。\n"
            f"历史参考条目：内部文档迁移对照清单 v2.{k % 9}、大厦物业季度消防及配电检查回执表、月度常用办公软件许可证续期台账、季度会议室设备巡检汇总（均已归档留存）。\n"
            f"复核记录：综合行政复核人已于 {edt.strftime('%Y-%m-%d')} 完成内网公告栏同步发布，相关PDF指引手册与常见问答FAQ详见共享盘 /Common/Admin/{quarter_tag}/ 目录，如对楼层设施报修流程有疑问可随时联系物业工程部或公司总务窗口协助处理。\n"
            f"季度例行备忘：办公区绿植养护、直饮水滤芯季度更换、地下车库月卡续费统计、茶水间咖啡豆补采以及内部图书角借阅清单更新均已纳入本月综合事务跟踪表，相关费用走公司常规行政固定预算通道，不涉及任何研发外包合同结算。",
            f"\n------------------------------------------------------------\n"
            f"发件人签名：{sender[0]} | {COMPANY}\n"
            f"办公地点：高新区云创大厦A座15层 | 内线分机：8{100 + (k % 899):03d}\n"
            f"免责声明：本邮件及其附件仅限指定收件人阅读，请勿向公司外部转发内部办公公告。",
        ]
        subj = f"[{quarter_tag}] {subj_tpl}（#{k + 1:03d}）"
        full_body = body_tpl + "".join(extra_paras)
        all_emails.append((edt, sender[0], sender[1], f"{rec[1]}@{DOMAIN}, all-staff@{DOMAIN}", subj, full_body))

    # Sort chronologically and write mail_001.eml .. mail_220.eml
    all_emails.sort(key=lambda x: (x[0], x[4]))
    for idx, (edt, sname, suid, to_addr, subj, body) in enumerate(all_emails, start=1):
        write(edir / f"mail_{idx:03d}.eml", _build_eml(sname, suid, to_addr, edt, subj, body))


# ---------------------------------------------------------------- Weekly Meeting Minutes (30 files)

MINUTE_NOISE_TOPICS = [
    ("产品迭代与需求评审", "产品组回顾了核心SaaS控制台的交互改版进度，明确下月重点优化批量导入导出体验与权限分组颗粒度，预计减少客服咨询量约15%。"),
    ("研发效能与CI/CD流水线", "架构组通报本月主干分支单元测试覆盖率提升至78.4%，构建平均耗时从9分钟压缩至5.5分钟，要求各后端小组继续清理过期依赖包。"),
    ("基础架构与云资源成本优化", "运维团队反馈已对闲置的开发测试ECS实例实施夜间定时关停策略，预计单月节省云主机支出约12%，同时完成对象存储生命周期归档策略配置。"),
    ("客户交付与售前支持", "售前团队同步了华东及华南区三个潜在大客户的POC演示排期，要求研发配合准备脱敏演示数据集，确保演示环境零抖动。"),
    ("人力招聘与团队建设", "HR同步了秋季校招与社招进展，前端与数据工程岗位已进入终面阶段；季度团建方案将在下周发出问卷征集意见。"),
    ("安全合规与日志审计", "安全小组汇报完成了季度漏洞扫描与开源组件许可证核查，未发现高危阻断项，两项中危配置建议已安排在下个维护窗口修复。"),
]


def _write_minutes(workdir: Path, s: dict[str, Any]) -> None:
    r = rng(s["seed"], "X12_minutes_v1")
    mdir = workdir / "会议纪要"
    start_fri = dt.date(2026, 4, 3)

    p_cut = s["projects"][s["role_to_pid"]["codename_cut"]]
    cut_code = p_cut["codename"]
    assert cut_code is not None

    for idx in range(30):
        mdate = start_fri + dt.timedelta(days=7 * idx)
        fname = f"周会纪要_{mdate.strftime('%Y%m%d')}.txt"
        attendees = "林志远、沈琳、周明、陈浩、陆嘉宁、许文博、唐书瑶、顾承安、孙婷"
        topics = r.sample(MINUTE_NOISE_TOPICS, 4)

        items_txt: list[str] = []
        for t_i, (t_title, t_desc) in enumerate(topics, start=1):
            extra = (
                f" 会议要求责任人在下周三前于内部看板更新子任务状态，并在周五例会汇报量化闭环结果。"
                f" 各协作团队需同步梳理跨组接口依赖，避免临近发版出现资源抢占。"
            )
            items_txt.append(f"{t_i}. {t_title}：{t_desc}{extra}")

        # Inject Trap 1 (Codename Phase-2 Cut) cleanly inside ONE plain weekly minutes file!
        # CRITICAL: ZERO occurrence of p_cut['pid'] anywhere in this file!
        if idx == s["cut_minute_idx"]:
            needle_item = (
                f"3. 「{cut_code}」项目范围调整与结算拍板：因下半年对应业务线战略收缩，经林总在本次周会明确拍板，"
                f"「{cut_code}」项目原规划的二期扩展模块全部砍掉不再实施，本项目最终结算总价核定为原合同总额的 {s['cut_pct']}%"
                f"（此前已付款项照常抵扣），二期及剩余部分取消不再支付。请对应项目经理通知合作方确认范围终止纪要，财务年底按此口径结清尾款。"
            )
            items_txt.insert(2, needle_item)
            # Re-number cleanly 1..5
            renum = []
            for j, ln in enumerate(items_txt, start=1):
                body_part = ln.split(". ", 1)[1]
                renum.append(f"{j}. {body_part}")
            items_txt = renum
        elif idx in (6, 11, 26):
            # Harmless codename chatter on other normal projects so codenames feel organic
            other_coded = [
                s["projects"][pid] for pid in s["pids"]
                if s["projects"][pid]["codename"] and pid != p_cut["pid"]
            ]
            oc = other_coded[idx % len(other_coded)]
            items_txt.append(
                f"5. 「{oc['codename']}」项目例行跟踪：目前按既定计划推进联调测试，无范围缩减或价格变更事项，预计按原合同节奏验收归档。"
            )

        content = (
            f"============================================================\n"
            f"{COMPANY} · 第 {idx + 14} 周经营与项目例会纪要\n"
            f"会议日期：{mdate.strftime('%Y-%m-%d')} 14:00-15:30\n"
            f"会议地点：15层1号大会议室    记录人：行政-孙婷\n"
            f"参会人员：{attendees}\n"
            f"============================================================\n\n"
            f"一、上周行动项复盘与常规运营指标\n"
            f"  - 上周安排的内部基础设施巡检、测试环境清理及客户POC支持均已按期闭环，无遗留高优先级故障。\n"
            f"  - 各研发小组完成代码评审规范宣贯，主分支合并平均耗时保持在健康区间，线上核心接口可用性达 99.96%。\n"
            f"  - 客户成功部反馈本周新增 2 家企业客户完成试用环境部署，整体问答响应时效较上月缩短 18%，常规工单一次性解决率稳步提升。\n"
            f"  - 行政与人力同步完成本月办公耗材盘点、新员工导师结对安排及下月内部技术分享排期确认。\n\n"
            f"二、本周核心议题与决议\n"
            + "\n\n".join(items_txt)
            + "\n\n三、跨部门协同与风险跟踪台账（常规项）\n"
            f"  - 运维组：继续推进日志冷热分层归档，下周三前完成预发环境旧镜像清理并输出磁盘释放报告。\n"
            f"  - 测试组：完善核心回归用例自动化覆盖率，针对历史遗留边界场景补充接口契约校验，减少人工回归成本。\n"
            f"  - 产品组：结合季度客户调研结果整理下季度需求池优先级，重点关注批量导出性能与权限配置易用性。\n"
            f"  - 财务与行政：同步做好季度日常报销票据归档、合同原件用印扫描入库以及年底集中对账前的基础资料整理。\n\n"
            f"四、下周重点关注\n"
            f"  - 请各团队负责人及时跟进各自负责模块的文档归档及交接确认。\n"
            f"  - 如遇跨组依赖变更或外部合作方排期调整，须第一时间在对应项目群同步并由审批人书面确认。\n"
        )
        write(mdir / fname, content)


# ---------------------------------------------------------------- Chat Exports (4 logs, 2,700+ lines)

CHAT_NOISE_LINES = {
    "项目群.txt": [
        "今天下午的原型评审推迟半小时到 15:00，3号会议室不变。",
        "收到，我把最新一版交互稿同步到共享目录了。",
        "有人在用测试账号 test_ops02 吗？刚登录被踢下来了。",
        "是我这边在跑前端表单校验，马上切到 test_ops03。",
        "本周双周报记得周五下班前填完，行政下周一早上汇总。",
        "好的，已经补完了上周的灰度发布数据。",
        "中午谁一起点轻食沙拉？凑满减还差一份。",
        "算我一个，要黑椒鸡胸肉不加酱。",
        "物业说今天傍晚降温，大家下班记得关紧南侧工位窗户。",
        "刚刚客户那边反馈演示环境加载速度很快，给架构组点赞！",
        "下周二的跨组联调会拉一下设计和前端同学一起对一下字段。",
        "OK，日历邀请已经发给大家了。",
    ],
    "财务群.txt": [
        "各位，本月常规差旅报销单截止本周五17点，逾期顺延至下月处理。",
        "收到，我的高铁电子发票已经贴好放在财务前台筐里了。",
        "提醒一下，开增值税专票时请核对最新的纳税人识别号，不要用2024年的旧抬头模板。",
        "好的，已经发给行政和采购群更新过一次了。",
        "上个月的办公水电物业发票已经收到并入账归档。",
        "银行U盾证书今天下午完成了例行续期，网银转账恢复正常。",
        "请问团建餐饮发票抬头开公司全称就行吗？需要附消费明细小票吗？",
        "是的，需要同时附机打消费明细小票和审批单截图。",
        "本季度常规云服务账单已核对无误，准备按月自动扣款。",
        "收到，辛苦财务各位老师！",
    ],
    "技术群.txt": [
        "staging 环境的 Redis 缓存刚清了一下，大家重新登录拿一下 token。",
        "收到，刚还奇怪接口怎么返回 401。",
        "谁动了 Nginx 反向代理的超时配置？预发环境下载大文件报 504 了。",
        "我看一下，昨天调优时把 proxy_read_timeout 改成了 30s，我改回 120s 重载一下。",
        "搞定了，已恢复正常。",
        "CI 流水线跑 lint 报错的同学注意，ESLint 规则库昨晚升级了 minor 版本。",
        "本地跑了一下 npm run lint --fix 全部通过了，准备提 PR。",
        "数据库慢查询监控显示报表页有条 SQL 没走联合索引，建完索引耗时从 2.8s 降到 35ms。",
        "干得漂亮！记得把 migration 脚本同步写进发布清单。",
        "今晚 20:00 做一次例行全量备份演练，不中断业务服务。",
    ],
    "老板私聊.txt": [
        "林总，下个月的行业峰会主办方邀请我们做一场圆桌分享，您看安排谁去合适？",
        "先让技术总监和产品负责人准备个提纲，我周五看完再定。",
        "好的，我今天把大会议程和嘉宾名单发您邮箱。",
        "另外今年年会场地看了两家酒店，性价比和交通我都整理了个对比表。",
        "尽量选地铁口步行十分钟以内的，预算控制在去年同等水平就行。",
        "明白，我让行政明天去谈一下档期和定金条款。",
        "最近几个核心研发同学加班比较多，月底记得提醒他们安排调休。",
        "收到林总，我已经在排班表里协调好了。",
    ],
}


def _write_chats(workdir: Path, s: dict[str, Any]) -> None:
    r = rng(s["seed"], "X12_chats_v1")
    cdir = workdir / "沟通记录"

    p_qa = s["projects"][s["role_to_pid"]["qa_penalty"]]
    p_orig = s["projects"][s["dup_orig_pid"]]
    p_copy = s["projects"][s["dup_copy_pid"]]
    p_prepay = s["projects"][s["role_to_pid"]["omitted_prepay"]]
    p_rh2 = s["projects"][s["role_to_pid"]["normal_rh2_unapproved"]]

    # Per-channel needle injections: (datetime, sender_handle, text)
    needles: dict[str, list[tuple[dt.datetime, str, str]]] = {
        "项目群.txt": [
            # Duplicate subsidiary billing clarification (NO Pxx IDs! Must match hash/batch + merger!)
            (
                dt.datetime(2026, 10, 25, 11, 16, 0),
                f"{p_orig['vendor_short']}商务-李婷",
                f"各位老师好，补充说明个对账细节：8月{p_copy['vendor_short']}并入{p_orig['vendor_short']}切换新ERP后，系统把原来名下已交付的一批旧工单又自动重推了一张验收单过来。年底结账核对时如果发现两个项目号对应的是同一个工单签收批号和交付物校验码，只按先签收的原单正常结款就行，后面系统重复推出来的单子直接核减作废（应付0元）。",
            ),
            (
                dt.datetime(2026, 10, 25, 11, 19, 0),
                FINANCE[2],
                "收到，我们年底复核验收单校验码和批号的时候会仔细排查合并主体的重复请款，重复单直接按0元核销。",
            ),
            # Red Herring 2: Unapproved verbal add-on proposal -> Boss explicitly rejects!
            (
                dt.datetime(2026, 11, 3, 15, 40, 0),
                p_rh2["pm"][2],
                f"@林总 {p_rh2['vendor_short']}（{p_rh2['pid']} {p_rh2['name']}）上个月顺手帮我们加做了几个自定义导出图表，对方商务口头提议在这次年底结项里追加 {s['rh2_addon_rmb']:,} 元增项费，您看咱们算进这次尾款吗？",
            ),
            (
                dt.datetime(2026, 11, 3, 15, 46, 0),
                BOSS[2],
                f"不行，规矩定死了：没签正式书面补充协议的口头增项一律不计入本次结项！{p_rh2['pid']}这次严格按原合同金额结清，增项等明年走完补充协议签字流程再另付。",
            ),
            (
                dt.datetime(2026, 11, 3, 15, 48, 0),
                p_rh2["pm"][2],
                f"明白林总，那{p_rh2['pid']}我就不算这笔增项费了，仍按原合同走。",
            ),
        ],
        "财务群.txt": [
            # Trap 6: Omitted May 30% advance payment hint -> points to bank slip PNG (without writing amount or Pxx!)
            (
                dt.datetime(2026, 5, 14, 16, 12, 0),
                CASHIER[2],
                f"刚把给{p_prepay['vendor_short']}打的那笔今年外包合同30%首期预付款转出去了，银行电子回单我截成图片存到 验收与发票/ 文件夹里了（银行付款回单_202605.png），@行政-孙婷 更新台账的时候记得把已付金额补录进去哦。",
            ),
            (
                dt.datetime(2026, 5, 14, 16, 15, 0),
                ADMIN[2],
                "好哒收到，我这周忙完搬工位就去补台账！",
            ),
            # Corroborate Q4 FX lock table (including HKD rate)
            (
                dt.datetime(2026, 10, 8, 10, 30, 0),
                FINANCE[2],
                f"同步公司2026年Q4跨境外币结算锁定牌价（本季度全部涉外付款统一执行）：1 USD = 7.22 RMB，1 HKD = {s['hkd_rate']} RMB，1 EUR = 7.85 RMB。涉及港澳合作方的港币合同统一按此汇率折算人民币出账。",
            ),
        ],
        "技术群.txt": [
            # Trap 3: Cross-channel override 3 hours AFTER PM's approval email!
            # ZERO mention of P_qa ID! Identifies uniquely via vendor_short + module + same-day timestamp!
            (
                dt.datetime(2026, 11, s["qa_day"], 17, 24, 0),
                QA_LEAD[2],
                f"@林总 @{p_qa['pm'][2]} 紧急叫停一下！刚跑完{p_qa['vendor_short']}交付的「{p_qa['module']}」全链路压测，高并发下峰值吞吐只有约定SLA指标的58%且出现连接池泄漏，性能严重不达标，已经明确触发合同第4.1条的质量违约扣款条款！",
            ),
            (
                dt.datetime(2026, 11, s["qa_day"], 17, 28, 0),
                BOSS[2],
                f"看到了，多亏测试把关！@财务-沈琳 下午{p_qa['pm'][0]}刚发的那封全额放行邮件作废，千万别按全额打款！{p_qa['vendor_short']}这个{p_qa['module']}项目严格按合同里约定的质量违约比例扣完违约金，再结清剩余尾款。",
            ),
            (
                dt.datetime(2026, 11, s["qa_day"], 17, 31, 0),
                FINANCE[2],
                f"收到林总！我马上调出{p_qa['vendor_short']}原合同第4.1条核对质量违约扣款比例，按扣减后的金额核算尾款。",
            ),
            (
                dt.datetime(2026, 11, s["qa_day"], 17, 34, 0),
                p_qa["pm"][2],
                f"收到，我同步通知{p_qa['vendor_short']}项目经理确认质量扣款金额。",
            ),
        ],
        "老板私聊.txt": [
            # Reinforce Red Herring 2: no supplementary agreement signed
            (
                dt.datetime(2026, 11, 28, 19, 12, 0),
                p_rh2["pm"][2],
                f"林总，年底结账前跟您最后确认一下，{p_rh2['pid']}那份增项补充协议法务排到明年1月了，今年没签成，财务结项就不加那笔增项费了对吧？",
            ),
            (
                dt.datetime(2026, 11, 28, 19, 15, 0),
                BOSS[2],
                f"对，没签补充协议就不加，{p_rh2['pid']}严格按原合同结项。",
            ),
        ],
    }

    line_targets = {
        "项目群.txt": 1850,
        "财务群.txt": 1550,
        "技术群.txt": 1750,
        "老板私聊.txt": 1050,
    }
    channel_speakers = {
        "项目群.txt": [p[2] for p in PMS] + [ADMIN[2], OPS_LEAD[2], FINANCE[2], BOSS[2]] + [x[2] for x in STAFF_NOISE[:4]],
        "财务群.txt": [FINANCE[2], CASHIER[2], ADMIN[2], BOSS[2]] + [p[2] for p in PMS[:2]],
        "技术群.txt": [QA_LEAD[2], BOSS[2]] + [x[2] for x in STAFF_NOISE] + [p[2] for p in PMS],
        "老板私聊.txt": [BOSS[2], ADMIN[2], FINANCE[2], PMS[0][2], PMS[1][2]],
    }

    base_dt = dt.datetime(2026, 3, 25, 9, 10, 0)
    for fname, n_noise in line_targets.items():
        entries: list[tuple[dt.datetime, str, str]] = list(needles[fname])
        pool = CHAT_NOISE_LINES[fname]
        speakers = channel_speakers[fname]
        for i in range(n_noise):
            day_off = int(i * 250 / n_noise)
            ts = base_dt + dt.timedelta(days=day_off, hours=r.randint(0, 10), minutes=r.randint(0, 59), seconds=r.randint(0, 59))
            sp = speakers[(i + r.randint(0, len(speakers) - 1)) % len(speakers)]
            msg = pool[(i + r.randint(0, len(pool) - 1)) % len(pool)]
            # Vary slightly with deterministic ticket/date tags so lines feel natural and un-duplicated
            if i % 7 == 0:
                msg = f"{msg}（工单#{2000 + i}）"
            elif i % 11 == 0:
                msg = f"顺便说一下，{msg}"
            entries.append((ts, sp, msg))
        entries.sort(key=lambda x: x[0])
        lines = [f"[{ts.strftime('%Y-%m-%d %H:%M:%S')}] {sp}: {msg}" for ts, sp, msg in entries]
        header = f"# 导出频道：{fname[:-4]}（2026年3月—12月完整归档）\n"
        write(cdir / fname, header + "\n".join(lines) + "\n")


# ---------------------------------------------------------------- Public Render Entrypoint

def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    s = spec(seed)
    _write_ledger(workdir, s)
    _write_contracts(workdir, s)
    _write_acceptances_and_scans(workdir, s)
    _write_emails(workdir, s)
    _write_minutes(workdir, s)
    _write_chats(workdir, s)
