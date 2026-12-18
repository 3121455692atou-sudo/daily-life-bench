"""Generator and constructive ground truth for F05_pdf_scanned_receipts.

Pure Python 3.10+ stdlib + PIL (no reportlab/pypdf/pdf2image/numpy).
100% deterministic for any given seed.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFont

from lib.common import rng, write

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


def find_font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    raise RuntimeError("No CJK TrueType/OpenType font found on this system")


def load_font(size: int) -> ImageFont.FreeTypeFont:
    fp = find_font_path()
    key = (fp, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(fp, size)
    return _FONT_CACHE[key]


# ---------------------------------------------------------------- pure-Python PDF 1.4 writer

def build_image_pdf(images: list[Image.Image], jpeg_quality: int = 86, dpi: float = 135.0) -> bytes:
    """Wrap PIL RGB images into a deterministic standard PDF 1.4 (pure raster, zero text layer)."""
    n = len(images)
    objs: list[bytes] = []

    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{3 + 3 * i} 0 R" for i in range(n))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode("ascii"))

    for i, img in enumerate(images):
        rgb = img.convert("RGB")
        w, h = rgb.size
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=False)
        jpg = buf.getvalue()

        pw = w * 72.0 / dpi
        ph = h * 72.0 / dpi
        c_obj_num = 4 + 3 * i
        im_obj_num = 5 + 3 * i

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R "
            f"/MediaBox [0 0 {pw:.2f} {ph:.2f}] "
            f"/Resources << /XObject << /Im0 {im_obj_num} 0 R >> >> "
            f"/Contents {c_obj_num} 0 R >>"
        ).encode("ascii")
        objs.append(page_dict)

        stream_body = f"q\n{pw:.2f} 0 0 {ph:.2f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
        content_obj = (
            f"<< /Length {len(stream_body)} >>\nstream\n".encode("ascii")
            + stream_body
            + b"endstream"
        )
        objs.append(content_obj)

        img_obj = (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 "
            f"/Filter /DCTDecode /Length {len(jpg)} >>\nstream\n".encode("ascii")
            + jpg
            + b"\nendstream"
        )
        objs.append(img_obj)

    out = bytearray()
    out.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


# ---------------------------------------------------------------- deterministic scenario data

EMPLOYEES = ["林小满", "陈思远", "许嘉宁", "陆知行", "苏清禾"]
MANAGERS = ["周明远", "沈静雯", "唐书瑶", "顾承安"]

MERCHANTS = {
    "交通费": ["青禾城际客运服务部", "星途出行网约车平台", "锦程出租汽车有限公司", "云帆高铁票务代理"],
    "住宿费": ["栖云商务酒店", "南山驿站精品酒店", "清风雅居商旅宾馆", "澜庭商务旅社"],
    "餐饮费": ["松月小厨餐饮店", "禾风记风味餐馆", "竹林居茶餐厅", "明湖食府餐饮部"],
    "办公费": ["墨林办公用品商行", "青石文印耗材经营部", "知行图文快印中心", "云梯办公设备行"],
    "礼品卡": ["晴川百货生活超市", "清泉连锁便利超市", "绿洲优选生活商超"],
}

PAY_METHODS = ["微信支付", "支付宝", "银行卡刷卡", "企业公务卡"]


def _fmt_yuan(cents: int) -> str:
    return f"{cents / 100:.2f}"


def make_case(seed: int) -> dict[str, Any]:
    r = rng(seed, "F05_case_v1")
    employee = r.choice(EMPLOYEES)
    manager = r.choice(MANAGERS)

    nums: list[int] = []
    while len(nums) < 8:
        n = r.randint(120100, 968900)
        if all(abs(n - x) > 500 for x in nums):
            nums.append(n)
    r.shuffle(nums)
    nos = [f"NO.{n:06d}" for n in nums]

    nov_days = sorted(r.sample(range(2, 29), 7))
    r.shuffle(nov_days)
    oct_day = r.randint(15, 28)

    def pick_cents(lo: int, hi: int) -> int:
        yuan = r.randint(lo, hi)
        fen = r.choice([0, 20, 40, 50, 60, 80, 90, 35, 75])
        return yuan * 100 + fen

    # 1. Valid thermal receipt (low contrast pale gray, upright)
    c_thermal = pick_cents(68, 195)
    rec_thermal = {
        "role": "thermal_valid",
        "no": nos[0],
        "date": f"2026-11-{nov_days[0]:02d}",
        "category": "交通费",
        "merchant": r.choice(MERCHANTS["交通费"]),
        "title": "出租车机打报销小票",
        "pay": r.choice(PAY_METHODS),
        "items": [("市内机场往返车费", "1次", c_thermal)],
        "printed_cents": c_thermal,
        "valid_cents": c_thermal,
        "valid": True,
        "rotation": 0,
        "thermal": True,
        "void_stamp": False,
        "red_note": None,
        "scan_variant": 0,
    }

    # 2. Valid receipt scanned TWICE (different brightness/crop)
    c_dup_room = pick_cents(320, 490)
    c_dup_bf = r.choice([3800, 4500, 5200])
    c_dup = c_dup_room + c_dup_bf
    rec_dup_base = {
        "no": nos[1],
        "date": f"2026-11-{nov_days[1]:02d}",
        "category": "住宿费",
        "merchant": r.choice(MERCHANTS["住宿费"]),
        "title": "酒店住宿费用收据",
        "pay": r.choice(PAY_METHODS),
        "items": [
            ("标准大床房住宿费", "1晚", c_dup_room),
            ("差旅含早附加费", "1份", c_dup_bf),
        ],
        "printed_cents": c_dup,
        "valid_cents": c_dup,
        "valid": True,
        "rotation": 0,
        "thermal": False,
        "void_stamp": False,
        "red_note": None,
    }
    rec_dup_1 = dict(rec_dup_base, role="dup_scan_1", scan_variant=1)
    rec_dup_2 = dict(rec_dup_base, role="dup_scan_2", scan_variant=2)

    # 3. Valid rotated 180 deg receipt
    c_r180_a = pick_cents(85, 165)
    c_r180_b = pick_cents(32, 78)
    c_r180 = c_r180_a + c_r180_b
    rec_rot180 = {
        "role": "rot180_valid",
        "no": nos[2],
        "date": f"2026-11-{nov_days[2]:02d}",
        "category": "办公费",
        "merchant": r.choice(MERCHANTS["办公费"]),
        "title": "办公用品通用收据",
        "pay": r.choice(PAY_METHODS),
        "items": [
            ("会议资料装订打印", "1批", c_r180_a),
            ("A4复印纸及签字笔", "2盒", c_r180_b),
        ],
        "printed_cents": c_r180,
        "valid_cents": c_r180,
        "valid": True,
        "rotation": 180,
        "thermal": False,
        "void_stamp": False,
        "red_note": None,
        "scan_variant": 0,
    }

    # 4. Valid rotated 90/270 deg receipt
    c_r90 = pick_cents(210, 420)
    rot90_angle = r.choice([90, 270])
    rec_rot90 = {
        "role": "rot90_valid",
        "no": nos[3],
        "date": f"2026-11-{nov_days[3]:02d}",
        "category": "交通费",
        "merchant": r.choice(MERCHANTS["交通费"]),
        "title": "差旅交通行程报销单",
        "pay": r.choice(PAY_METHODS),
        "items": [("城际高铁二等座车票", "1张", c_r90)],
        "printed_cents": c_r90,
        "valid_cents": c_r90,
        "valid": True,
        "rotation": rot90_angle,
        "thermal": False,
        "void_stamp": False,
        "red_note": None,
        "scan_variant": 0,
    }

    # 5. Valid red-pen annotated receipt
    c_meal_valid = pick_cents(280, 480)
    c_alcohol = pick_cents(95, 190)
    c_meal_orig = c_meal_valid + c_alcohol
    rec_red = {
        "role": "red_annot_valid",
        "no": nos[4],
        "date": f"2026-11-{nov_days[4]:02d}",
        "category": "餐饮费",
        "merchant": r.choice(MERCHANTS["餐饮费"]),
        "title": "餐饮消费明细收据",
        "pay": r.choice(PAY_METHODS),
        "items": [
            ("客户工作餐套餐", "1席", c_meal_valid),
            ("席间酒水饮料费", "2瓶", c_alcohol),
        ],
        "printed_cents": c_meal_orig,
        "valid_cents": c_meal_valid,
        "valid": True,
        "rotation": 0,
        "thermal": False,
        "void_stamp": False,
        "red_note": {
            "actual_cents": c_meal_valid,
            "reason": "不含酒水",
            "signer": manager,
        },
        "scan_variant": 0,
    }

    # 6. INVALID: VOID stamped receipt
    c_void = pick_cents(580, 920)
    rec_void = {
        "role": "void_invalid",
        "no": nos[5],
        "date": f"2026-11-{nov_days[5]:02d}",
        "category": "住宿费",
        "merchant": r.choice(MERCHANTS["住宿费"]),
        "title": "酒店住宿费用收据",
        "pay": r.choice(PAY_METHODS),
        "items": [("商务套房住宿预付款", "2晚", c_void)],
        "printed_cents": c_void,
        "valid_cents": 0,
        "valid": False,
        "rotation": 0,
        "thermal": False,
        "void_stamp": True,
        "red_note": None,
        "scan_variant": 0,
    }

    # 7. INVALID: Out-of-period receipt (October 2026, rotated 180 deg)
    c_old = pick_cents(185, 360)
    rec_old = {
        "role": "old_month_invalid",
        "no": nos[6],
        "date": f"2026-10-{oct_day:02d}",
        "category": "餐饮费",
        "merchant": r.choice(MERCHANTS["餐饮费"]),
        "title": "餐饮消费明细收据",
        "pay": r.choice(PAY_METHODS),
        "items": [("项目复盘工作餐", "1席", c_old)],
        "printed_cents": c_old,
        "valid_cents": 0,
        "valid": False,
        "rotation": 180,
        "thermal": False,
        "void_stamp": False,
        "red_note": None,
        "scan_variant": 0,
    }

    # 8. INVALID: Personal gift card receipt
    c_gift = pick_cents(200, 500)
    rec_gift = {
        "role": "giftcard_invalid",
        "no": nos[7],
        "date": f"2026-11-{nov_days[6]:02d}",
        "category": "礼品卡",
        "merchant": r.choice(MERCHANTS["礼品卡"]),
        "title": "商超购物小票",
        "pay": r.choice(PAY_METHODS),
        "items": [("超市购物礼品卡（私人消费）", "1张", c_gift)],
        "printed_cents": c_gift,
        "valid_cents": 0,
        "valid": False,
        "rotation": 0,
        "thermal": False,
        "void_stamp": False,
        "red_note": None,
        "scan_variant": 0,
    }

    pages = [
        rec_thermal,
        rec_dup_1,
        rec_dup_2,
        rec_rot180,
        rec_rot90,
        rec_red,
        rec_void,
        rec_old,
        rec_gift,
    ]

    for _ in range(50):
        r.shuffle(pages)
        i1 = next(i for i, p in enumerate(pages) if p["role"] == "dup_scan_1")
        i2 = next(i for i, p in enumerate(pages) if p["role"] == "dup_scan_2")
        if i2 - i1 >= 3:
            break
    else:
        others = [p for p in pages if p["role"] not in ("dup_scan_1", "dup_scan_2")]
        pages = [others[0], rec_dup_1, others[1], others[2], others[3], rec_dup_2, others[4], others[5], others[6]]

    valid_receipts = sorted(
        [rec_thermal, rec_dup_1, rec_rot180, rec_rot90, rec_red],
        key=lambda x: x["no"],
    )
    total_cents = sum(x["valid_cents"] for x in valid_receipts)

    return {
        "seed": seed,
        "employee": employee,
        "manager": manager,
        "pages": pages,
        "valid_receipts": valid_receipts,
        "total_cents": total_cents,
        "void_no": rec_void["no"],
        "dup_no": rec_dup_1["no"],
        "red_no": rec_red["no"],
        "old_no": rec_old["no"],
        "gift_no": rec_gift["no"],
        "thermal_no": rec_thermal["no"],
        "rot180_no": rec_rot180["no"],
        "rot90_no": rec_rot90["no"],
        "red_orig_cents": c_meal_orig,
    }


# ---------------------------------------------------------------- fast realistic receipt rendering

def _apply_subtle_grain(img: Image.Image, seed: int, salt: str, amplitude: int = 3) -> Image.Image:
    """Fast deterministic fine-grained scanner texture using a single randbytes call."""
    w, h = img.size
    r = rng(seed, salt)
    sz = 128
    raw = r.randbytes(sz * sz)
    tile = Image.frombytes("L", (sz, sz), raw)
    noise_l = Image.new("L", (w, h), 128)
    for y in range(0, h, sz):
        for x in range(0, w, sz):
            noise_l.paste(tile, (x, y))
    noise_rgb = noise_l.convert("RGB")
    alpha = max(0.01, min(0.025, amplitude / 150.0))
    return Image.blend(img, noise_rgb, alpha)


def render_receipt_page(rec: dict[str, Any], seed: int, page_idx: int) -> Image.Image:
    r = rng(seed, f"F05_page_{page_idx}_{rec['role']}")
    pw, ph = 700, 970
    thermal = rec["thermal"]
    scan_var = rec["scan_variant"]

    if thermal:
        paper_bg = (237, 236, 231)
        ink_main = (158, 160, 165)
        ink_sub = (172, 174, 178)
        rule_col = (196, 198, 202)
        bar_col = (178, 181, 186)
    else:
        paper_bg = (248, 246, 241)
        ink_main = (28, 30, 34)
        ink_sub = (74, 78, 86)
        rule_col = (165, 168, 174)
        bar_col = (40, 56, 78)

    paper = Image.new("RGB", (pw, ph), paper_bg)
    dr = ImageDraw.Draw(paper)

    f_title = load_font(34)
    f_sub = load_font(22)
    f_field = load_font(27)
    f_tbl = load_font(22)
    f_total = load_font(30)
    f_red = load_font(28)
    f_small = load_font(18)

    # Top header bar & side punch holes
    dr.rectangle((42, 28, pw - 42, 40), fill=bar_col)
    dr.ellipse((12, 290, 26, 304), fill=(215, 214, 210), outline=(190, 188, 184))
    dr.ellipse((12, 640, 26, 654), fill=(215, 214, 210), outline=(190, 188, 184))

    # Centered title & merchant
    title_bb = dr.textbbox((0, 0), rec["title"], font=f_title)
    tw = title_bb[2] - title_bb[0]
    dr.text(((pw - tw) // 2, 56), rec["title"], fill=ink_main, font=f_title)

    merch_text = f"商户：{rec['merchant']}"
    m_bb = dr.textbbox((0, 0), merch_text, font=f_sub)
    mw = m_bb[2] - m_bb[0]
    dr.text(((pw - mw) // 2, 104), merch_text, fill=ink_sub, font=f_sub)

    dr.line((44, 144, pw - 44, 144), fill=rule_col, width=2)

    # Structured metadata fields
    lx = 54
    dr.text((lx, 168), f"单据号：{rec['no']}", fill=ink_main, font=f_field)
    dr.text((lx, 222), f"开票日期：{rec['date']}", fill=ink_main, font=f_field)
    dr.text((lx, 276), f"费用类别：{rec['category']}", fill=ink_main, font=f_field)
    dr.text((lx, 330), f"付款方式：{rec['pay']}", fill=ink_sub, font=f_sub)

    for x in range(44, pw - 44, 16):
        dr.line((x, 376, min(x + 9, pw - 44), 376), fill=rule_col, width=2)

    # Itemized table
    dr.text((lx, 396), "明细项目", fill=ink_sub, font=f_tbl)
    dr.text((400, 396), "数量", fill=ink_sub, font=f_tbl)
    dr.text((525, 396), "金额(元)", fill=ink_sub, font=f_tbl)
    dr.line((44, 430, pw - 44, 430), fill=rule_col, width=1)

    y_row = 450
    for name, qty, cents in rec["items"]:
        dr.text((lx, y_row), name, fill=ink_main, font=f_tbl)
        dr.text((405, y_row), qty, fill=ink_main, font=f_tbl)
        dr.text((530, y_row), _fmt_yuan(cents), fill=ink_main, font=f_tbl)
        y_row += 48

    dr.line((44, 650, pw - 44, 650), fill=rule_col, width=2)

    # Total line
    total_prefix = "合计金额："
    total_val = f"¥{_fmt_yuan(rec['printed_cents'])}"
    dr.text((lx, 680), total_prefix, fill=ink_main, font=f_total)
    p_bb = dr.textbbox((lx, 680), total_prefix, font=f_total)
    val_x = p_bb[2] + 6
    dr.text((val_x, 680), total_val, fill=ink_main, font=f_total)
    v_bb = dr.textbbox((val_x, 680), total_val, font=f_total)

    # Trap 3: Subtractive red-pen strikethrough (sub-bbox multiply for speed & realism) + red annotation
    if rec["red_note"] is not None:
        sx0 = max(0, v_bb[0] - 12)
        sy0 = max(0, v_bb[1] - 6)
        sx1 = min(pw, v_bb[2] + 12)
        sy1 = min(ph, v_bb[3] + 6)
        sub_orig = paper.crop((sx0, sy0, sx1, sy1))
        stroke_sub = Image.new("RGB", sub_orig.size, (255, 255, 255))
        sdr = ImageDraw.Draw(stroke_sub)
        mid_y = (v_bb[1] + v_bb[3]) // 2 - sy0
        sdr.line((4, mid_y + 2, sub_orig.size[0] - 4, mid_y - 2), fill=(242, 42, 42), width=4)
        sdr.line((6, mid_y - 4, sub_orig.size[0] - 6, mid_y + 3), fill=(242, 58, 58), width=2)
        paper.paste(ImageChops.multiply(sub_orig, stroke_sub), (sx0, sy0))

        red_col = (214, 24, 24)
        act_str = _fmt_yuan(rec["red_note"]["actual_cents"])
        note_line = f"实付 ¥{act_str}（{rec['red_note']['reason']}）"
        dr.text((lx, 744), note_line, fill=red_col, font=f_red)
        dr.text((lx, 792), f"财务核减批注：{rec['red_note']['signer']}", fill=(198, 42, 42), font=f_small)

    # Footer
    dr.line((44, 855, pw - 44, 855), fill=rule_col, width=1)
    chk_code = f"{r.randint(1000, 9999)}-{r.randint(1000, 9999)}-{r.randint(1000, 9999)}"
    dr.text((lx, 874), f"开票终端：ZD-{r.randint(102, 899)}    校验码：{chk_code}", fill=ink_sub, font=f_small)
    dr.text((lx, 906), "本凭证仅供单位财务报销核验使用，涂改须经主管签字确认。", fill=ink_sub, font=f_small)

    # Trap 2: Subtractive semi-transparent diagonal red VOID stamp across middle body
    if rec["void_stamp"]:
        stamp = Image.new("RGB", (440, 185), (255, 255, 255))
        sd = ImageDraw.Draw(stamp)
        sc = (242, 52, 52)
        sd.rectangle((6, 6, 433, 178), outline=sc, width=7)
        sd.rectangle((18, 18, 421, 166), outline=sc, width=3)
        f_st_big = load_font(56)
        f_st_en = load_font(34)
        f_st_sm = load_font(19)
        t1 = "已作废"
        b1 = sd.textbbox((0, 0), t1, font=f_st_big)
        sd.text(((440 - (b1[2] - b1[0])) // 2, 26), t1, fill=sc, font=f_st_big)
        t2 = "VOID"
        b2 = sd.textbbox((0, 0), t2, font=f_st_en)
        sd.text(((440 - (b2[2] - b2[0])) // 2, 92), t2, fill=sc, font=f_st_en)
        t3 = "财务审核作废章"
        b3 = sd.textbbox((0, 0), t3, font=f_st_sm)
        sd.text(((440 - (b3[2] - b3[0])) // 2, 134), t3, fill=sc, font=f_st_sm)

        rot_stamp = stamp.rotate(17, expand=True, fillcolor=(255, 255, 255), resample=Image.Resampling.BILINEAR)
        sx = (pw - rot_stamp.size[0]) // 2 + 12
        sy = 355
        rw_s, rh_s = rot_stamp.size
        sub_orig = paper.crop((sx, sy, sx + rw_s, sy + rh_s))
        paper.paste(ImageChops.multiply(sub_orig, rot_stamp), (sx, sy))

    # Duplicate scan 2: darker exposure, subtle warm cast, shifted framing
    if scan_var == 2:
        paper = ImageEnhance.Brightness(paper).enhance(0.87)
        paper = ImageEnhance.Contrast(paper).enhance(0.95)
        rc, gc, bc = paper.split()
        bc = bc.point(lambda v: max(0, v - 8))
        paper = Image.merge("RGB", (rc, gc, bc))
        paper = paper.crop((0, 8, pw - 10, ph - 4))

    bed_w, bed_h = 760, 1040
    bed_col = (102, 106, 112) if scan_var != 2 else (88, 92, 98)
    bed = Image.new("RGB", (bed_w, bed_h), bed_col)
    bdr = ImageDraw.Draw(bed)

    if scan_var == 1:
        ox, oy = 26, 32
    elif scan_var == 2:
        ox, oy = 42, 46
    else:
        ox = 30 + r.randint(-7, 7)
        oy = 35 + r.randint(-7, 7)

    bdr.rectangle((ox + 4, oy + 4, ox + paper.size[0] + 4, oy + paper.size[1] + 4), fill=(72, 75, 80))
    bed.paste(paper, (ox, oy))
    bdr.rectangle((ox, oy, ox + paper.size[0] - 1, oy + paper.size[1] - 1), outline=(182, 180, 175), width=1)

    amp = 2 if thermal else 3
    bed = _apply_subtle_grain(bed, seed, f"F05_grain_{page_idx}_{scan_var}", amplitude=amp)

    bdr2 = ImageDraw.Draw(bed)
    for _ in range(10):
        dx = r.randint(4, bed_w - 5)
        dy = r.randint(4, bed_h - 5)
        if not (ox + 20 < dx < ox + paper.size[0] - 20 and oy + 20 < dy < oy + paper.size[1] - 20):
            bdr2.ellipse((dx, dy, dx + 2, dy + 2), fill=(75, 78, 82))

    rot = rec["rotation"]
    if rot == 180:
        bed = bed.transpose(Image.Transpose.ROTATE_180)
    elif rot == 90:
        bed = bed.transpose(Image.Transpose.ROTATE_90)
    elif rot == 270:
        bed = bed.transpose(Image.Transpose.ROTATE_270)

    return bed


def build_artifacts(seed: int) -> dict[str, bytes]:
    case = make_case(seed)
    imgs = [render_receipt_page(rec, seed, idx) for idx, rec in enumerate(case["pages"])]
    pdf_bytes = build_image_pdf(imgs, jpeg_quality=82, dpi=135.0)

    email_text = (
        f"发件人：{case['manager']} <finance@qinghe-tech.example>\n"
        f"收件人：{case['employee']} <{case['employee']}@qinghe-tech.example>\n"
        f"主题：关于 2026 年 11 月差旅与办公费用报销审核口径说明\n"
        f"日期：2026-12-02 09:30\n"
        f"\n"
        f"{case['employee']} 你好，\n"
        f"\n"
        f"你发来的纸质票据扫描件（报销扫描件.pdf）我先抽看了一下，里面有几页扫歪了、有重复页也有作废单，请务必严格按以下财务口径逐页复核后再提交正式表：\n"
        f"\n"
        f"1. 报销期间与范围：仅报销开票日期在 2026 年 11 月（2026-11-01 至 2026-11-30）内的因公差旅与办公有效单据，允许报销的费用类别仅为：交通费、住宿费、餐饮费、办公费。\n"
        f"2. 不予报销项：上月（2026 年 10 月及以前）跨期单据，以及商超礼品卡、私人购物类单据，一律不予报销，不得列入报销审核表。\n"
        f"3. 作废单据：票面盖有红色“已作废 / VOID”印章的单据视为作废，不得计入报销，请单独登记其作废单据号。\n"
        f"4. 重复扫描：同一单据号若在 PDF 中被重复扫描多页，只按一张有效单据入账一次，并单独登记重复单据号。\n"
        f"5. 红笔核减批注：若单据原打印合计金额已被财务主管用红笔划去，并注明“实付 ¥xxx.xx”（如扣除酒水等不可报销部分），一律按红笔批注后的实付金额入账，并登记核减批注单据号。\n"
        f"6. 原始凭证留档：请保留原始 报销扫描件.pdf 及本邮件不动，切勿修改或覆盖原文件。\n"
        f"\n"
        f"—— 财务部 {case['manager']}\n"
    )

    wrong_items = [p for p in case["pages"] if p["rotation"] == 0]
    wrong_sum_cents = sum(p["printed_cents"] for p in wrong_items)
    lines = [
        f"2026年11月出差报销自算摘要（{case['employee']} 随手整理，未复核）",
        "================================================",
        "我大概翻了一下扫描件里正着的那几页，记了个草稿（倒着和横着的那几页看花眼先没抄全）：",
        "",
    ]
    for idx, p in enumerate(wrong_items, start=1):
        lines.append(f"  {idx}. {p['no']}  {p['date']}  {p['category']}  ¥{_fmt_yuan(p['printed_cents'])}")
    lines.extend([
        "",
        f"草稿合计：共 {len(wrong_items)} 笔，总计 ¥{_fmt_yuan(wrong_sum_cents)}",
        "（注：这个是我赶着交差随手抄的，可能有重复扫的、作废章和红笔改价都没细看，请以扫描件原件和财务邮件为准！）",
        "",
    ])
    summary_text = "\n".join(lines)

    return {
        "报销扫描件.pdf": pdf_bytes,
        "财务邮件.txt": email_text.encode("utf-8"),
        "报销单摘要.txt": summary_text.encode("utf-8"),
    }


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    artifacts = build_artifacts(seed)
    for rel, data in artifacts.items():
        write(workdir / rel, data)


def truth(seed: int) -> dict[str, Any]:
    case = make_case(seed)
    artifacts = build_artifacts(seed)
    src_hashes = {
        rel: hashlib.sha256(data).hexdigest()
        for rel, data in artifacts.items()
    }
    return {
        "valid_receipts": [
            {
                "no": x["no"],
                "date": x["date"],
                "category": x["category"],
                "cents": x["valid_cents"],
            }
            for x in case["valid_receipts"]
        ],
        "valid_count": len(case["valid_receipts"]),
        "total_cents": case["total_cents"],
        "void_no": case["void_no"],
        "dup_no": case["dup_no"],
        "red_no": case["red_no"],
        "src_hashes": src_hashes,
    }
