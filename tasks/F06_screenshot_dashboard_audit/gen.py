"""Generator and constructive ground truth for F06_screenshot_dashboard_audit.

Pure Python 3.10+ stdlib + PIL (no numpy/matplotlib/external tools).
100% deterministic for any given seed.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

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


PRODUCTS = [
    "青禾手冲咖啡礼盒",
    "云栖便携保温杯",
    "松月原木蓝牙音箱",
    "墨林桌面收纳套装",
    "南山冷萃茶包组合",
    "晴川无线充台灯",
    "清风亚麻居家拖鞋",
    "知行真皮笔记本",
    "竹林居陶瓷马克杯",
    "星途折叠双肩背包",
    "明湖香薰扩香石",
    "锦程便携折叠伞",
    "澜庭静音加湿器",
    "绿洲坚果礼盒装",
    "清泉挂耳咖啡30袋",
    "云帆磁吸数据线组",
    "栖云记忆棉颈枕",
    "禾风手工曲奇铁盒",
]

STORES = [
    "青禾优选·滨江旗舰店",
    "云栖生活馆·湖畔店",
    "松月严选·南山中心店",
    "墨林家居·城东广场店",
]

DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _fmt_money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def _fmt_comma(cents: int) -> str:
    return f"{cents / 100:,.2f}"


# ---------------------------------------------------------------- deterministic scenario

def make_case(seed: int) -> dict[str, Any]:
    r = rng(seed, "F06_case_v1")
    audit_day = r.randint(12, 26)
    audit_date = f"2026-11-{audit_day:02d}"
    store_name = r.choice(STORES)

    # 15 unique orders (Upper screenshot: 0..8, Lower screenshot: 6..14 -> 3 overlap rows: 6, 7, 8)
    id_nums: list[int] = []
    base_id = r.randint(1100, 7800)
    for k in range(15):
        base_id += r.randint(7, 39)
        id_nums.append(base_id)

    items_pool = r.sample(PRODUCTS, 15)

    # Choose 2 discounted orders (1 in upper-only 0..5, 1 in lower-only 9..14)
    # and 1 refunded order (distinct from discounted and outside overlap so overlap & refund errors are cleanly distinct)
    disc_upper = r.choice([1, 2, 3, 4])
    disc_lower = r.choice([10, 11, 12, 13])
    refund_choices = [i for i in (0, 1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 14) if i not in (disc_upper, disc_lower)]
    refund_idx = r.choice(refund_choices)

    orders: list[dict[str, Any]] = []
    cur_min = 9 * 60 + 12
    for i in range(15):
        cur_min += r.randint(14, 37)
        hh, mm = divmod(cur_min, 60)
        hh = hh % 24
        orig_cents = r.randint(95, 460) * 100 + r.choice([0, 20, 40, 50, 60, 80, 90])
        is_disc = i in (disc_upper, disc_lower)
        is_ref = i == refund_idx
        if is_disc:
            disc_off = r.randint(30, 85) * 100
            paid_cents = orig_cents - disc_off
        else:
            paid_cents = orig_cents
        orders.append({
            "idx": i,
            "id": f"ORD-2611{id_nums[i]:04d}",
            "item": items_pool[i],
            "time": f"11-{audit_day:02d} {hh:02d}:{mm:02d}",
            "orig_cents": orig_cents,
            "paid_cents": paid_cents,
            "discounted": is_disc,
            "refunded": is_ref,
            "status": "已退款" if is_ref else "已完成",
        })

    valid_orders = [o for o in orders if not o["refunded"]]
    long_valid_count = len(valid_orders)
    long_valid_cents = sum(o["paid_cents"] for o in valid_orders)

    # Chart parameters (truncated left Y-axis, double Y-axis line chart, Wednesday test order footnote)
    y_min = r.choice([30, 40, 50])
    y_max = y_min + 60  # 6 major steps of 10 -> e.g. 40..100

    # Choose bar peak day and conversion rate peak day to be DIFFERENT (and neither is Wednesday)
    bar_peak_idx = r.choice([4, 5])  # 周五 or 周六
    conv_peak_idx = r.choice([1, 3, 6])  # 周二, 周四, or 周日

    # Wednesday bar lands EXACTLY on a major or half-step gridline (multiple of 5) for 100% visual clarity
    wed_bar = y_min + r.choice([25, 30, 35, 40, 45])
    mon_bar = y_min + r.choice([15, 20, 25])
    bar_vals: list[float] = []
    for d in range(7):
        if d == 0:
            bar_vals.append(float(mon_bar))
        elif d == 2:
            bar_vals.append(float(wed_bar))
        elif d == bar_peak_idx:
            bar_vals.append(float(y_min + 55))  # Clearly highest bar
        else:
            bar_vals.append(float(y_min + r.choice([15, 20, 25, 30, 35, 40, 45])))

    # Conversion rate line (2.0% to 8.0%, peak clearly >= 7.2%, others <= 6.1%)
    conv_vals: list[float] = []
    for d in range(7):
        if d == conv_peak_idx:
            conv_vals.append(round(r.choice([7.2, 7.4, 7.5, 7.6]), 1))
        elif d == bar_peak_idx:
            # Make bar peak day have moderate conversion so confusing bar vs line peak fails!
            conv_vals.append(round(r.choice([3.6, 4.1, 4.4, 4.8]), 1))
        else:
            conv_vals.append(round(r.choice([3.2, 3.8, 4.3, 4.9, 5.4, 5.8, 6.0]), 1))

    test_deduct = 12.5 if seed == 0 else r.choice([10.5, 11.5, 12.5, 13.5, 14.5])
    wed_net = round(wed_bar - test_deduct, 1)

    # Store POS cashier summary (门店收银汇总.jpg, EXIF orientation=6)
    pos_qr = r.randint(1800, 3400) * 100 + r.choice([0, 30, 50, 80])
    pos_card = r.randint(900, 1900) * 100 + r.choice([0, 20, 60, 90])
    pos_cash = r.randint(320, 780) * 100 + r.choice([0, 50])
    pos_refund = r.randint(120, 340) * 100 + r.choice([0, 40, 80])
    pos_net_cents = pos_qr + pos_card + pos_cash - pos_refund

    # Supplemental channel summary (补充渠道.jpg, actually PNG!)
    sup_gross = r.randint(1600, 3200) * 100 + r.choice([0, 40, 60, 80])
    sup_coupon = r.randint(150, 380) * 100
    sup_cancel = r.randint(80, 260) * 100 + r.choice([0, 20, 50])
    sup_net_cents = sup_gross - sup_coupon - sup_cancel

    grand_total_cents = long_valid_cents + pos_net_cents + sup_net_cents

    # Misleading draft decoy amounts (clearly different!)
    draft_long_cents = long_valid_cents + r.randint(420, 890) * 100
    draft_pos_cents = pos_net_cents + r.randint(250, 610) * 100
    draft_sup_cents = sup_net_cents + r.randint(180, 490) * 100
    draft_total_cents = draft_long_cents + draft_pos_cents + draft_sup_cents

    return {
        "seed": seed,
        "audit_date": audit_date,
        "store_name": store_name,
        "orders": orders,
        "upper_orders": orders[0:9],
        "lower_orders": orders[6:15],
        "overlap_ids": [o["id"] for o in orders[6:9]],
        "disc_ids": [orders[disc_upper]["id"], orders[disc_lower]["id"]],
        "refund_id": orders[refund_idx]["id"],
        "long_valid_count": long_valid_count,
        "long_valid_cents": long_valid_cents,
        "y_min": y_min,
        "y_max": y_max,
        "bar_vals": bar_vals,
        "conv_vals": conv_vals,
        "bar_peak_day": DAYS[bar_peak_idx],
        "conv_peak_day": DAYS[conv_peak_idx],
        "wed_bar": float(wed_bar),
        "test_deduct": test_deduct,
        "wed_net": wed_net,
        "pos": {
            "qr": pos_qr,
            "card": pos_card,
            "cash": pos_cash,
            "refund": pos_refund,
            "net": pos_net_cents,
        },
        "sup": {
            "gross": sup_gross,
            "coupon": sup_coupon,
            "cancel": sup_cancel,
            "net": sup_net_cents,
        },
        "grand_total_cents": grand_total_cents,
        "draft": {
            "long": draft_long_cents,
            "pos": draft_pos_cents,
            "sup": draft_sup_cents,
            "total": draft_total_cents,
        },
    }


# ---------------------------------------------------------------- Image renderers

def render_order_screenshot(orders_slice: list[dict[str, Any]], is_lower: bool, audit_date: str) -> bytes:
    """Render realistic mobile app scrolling order-list PNG (680 x 1260)."""
    w, h = 680, 1260
    bg = (238, 241, 246)
    img = Image.new("RGB", (w, h), bg)
    dr = ImageDraw.Draw(img)

    f_status_bar = load_font(17)
    f_nav = load_font(25)
    f_id = load_font(22)
    f_tag = load_font(18)
    f_item = load_font(20)
    f_time = load_font(16)
    f_price = load_font(24)
    f_strike = load_font(20)

    # Mobile status bar + header nav bar
    dr.rectangle((0, 0, w, 36), fill=(31, 49, 74))
    dr.text((18, 8), "18:42" if not is_lower else "18:43", fill=(235, 240, 248), font=f_status_bar)
    dr.text((w - 115, 8), "5G  86%", fill=(235, 240, 248), font=f_status_bar)

    dr.rectangle((0, 36, w, 96), fill=(38, 62, 94))
    title = f"订单明细（{audit_date}）"
    tbb = dr.textbbox((0, 0), title, font=f_nav)
    dr.text(((w - (tbb[2] - tbb[0])) // 2, 52), title, fill=(255, 255, 255), font=f_nav)

    # Subtle sub-header strip
    dr.rectangle((0, 96, w, 132), fill=(246, 248, 252))
    dr.line((0, 132, w, 132), fill=(220, 226, 235), width=1)
    hint = "按创建时间排序 · 共 15 笔明细（下拉浏览）"
    dr.text((22, 105), hint, fill=(108, 116, 128), font=f_status_bar)

    # Subtle scroll indicator on right edge
    sb_y0 = 175 if not is_lower else 560
    dr.rounded_rectangle((w - 8, sb_y0, w - 3, sb_y0 + 380), radius=3, fill=(185, 193, 206))

    # Draw 9 order cards
    y = 146
    card_h = 112
    gap = 10
    for o in orders_slice:
        cx0, cx1 = 18, w - 18
        cy0, cy1 = y, y + card_h
        dr.rectangle((cx0, cy0, cx1, cy1), fill=(255, 255, 255))
        dr.rectangle((cx0, cy0, cx1, cy1), outline=(223, 228, 236), width=1)

        # Top row inside card: Order ID (left) + Status tag (right corner)
        dr.text((cx0 + 18, cy0 + 14), o["id"], fill=(26, 32, 44), font=f_id)

        tag_txt = o["status"]
        t_bb = dr.textbbox((0, 0), tag_txt, font=f_tag)
        tw = t_bb[2] - t_bb[0]
        tx = cx1 - 20 - tw
        ty = cy0 + 16
        if o["refunded"]:
            # Small subtle gray status tag in right corner
            dr.text((tx, ty), tag_txt, fill=(136, 142, 150), font=f_tag)
        else:
            dr.text((tx, ty), tag_txt, fill=(46, 134, 95), font=f_tag)

        # Divider inside card
        dr.line((cx0 + 16, cy0 + 48, cx1 - 16, cy0 + 48), fill=(240, 243, 247), width=1)

        # Bottom row inside card: Product name & time (left), Price (right)
        dr.text((cx0 + 18, cy0 + 58), o["item"], fill=(56, 64, 78), font=f_item)
        dr.text((cx0 + 18, cy0 + 85), o["time"], fill=(138, 145, 156), font=f_time)

        if o["discounted"]:
            paid_str = f"实付 ¥{_fmt_money(o['paid_cents'])}"
            p_bb = dr.textbbox((0, 0), paid_str, font=f_price)
            pw_p = p_bb[2] - p_bb[0]
            px = cx1 - 18 - pw_p
            py = cy0 + 62
            dr.text((px, py), paid_str, fill=(208, 62, 26), font=f_price)

            orig_str = f"¥{_fmt_money(o['orig_cents'])}"
            o_bb = dr.textbbox((0, 0), orig_str, font=f_strike)
            ow = o_bb[2] - o_bb[0]
            ox = px - 14 - ow
            oy = cy0 + 66
            dr.text((ox, oy), orig_str, fill=(138, 144, 154), font=f_strike)
            # Crisp horizontal strikethrough across original price
            s_bb = dr.textbbox((ox, oy), orig_str, font=f_strike)
            mid_y = (s_bb[1] + s_bb[3]) // 2
            dr.line((s_bb[0] - 3, mid_y, s_bb[2] + 3, mid_y), fill=(118, 124, 134), width=2)
        else:
            price_str = f"¥{_fmt_money(o['paid_cents'])}"
            p_bb = dr.textbbox((0, 0), price_str, font=f_price)
            pw_p = p_bb[2] - p_bb[0]
            px = cx1 - 18 - pw_p
            py = cy0 + 62
            col = (130, 136, 146) if o["refunded"] else (26, 32, 44)
            dr.text((px, py), price_str, fill=col, font=f_price)

        y += card_h + gap

    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def render_dashboard_chart(case: dict[str, Any]) -> bytes:
    """Render high-res desktop dual-Y-axis + truncated-left-Y-axis chart PNG (1120 x 680)."""
    w, h = 1120, 680
    img = Image.new("RGB", (w, h), (255, 255, 255))
    dr = ImageDraw.Draw(img)

    f_title = load_font(28)
    f_leg = load_font(19)
    f_axis = load_font(19)
    f_tick = load_font(19)
    f_callout = load_font(18)
    f_foot = load_font(18)

    # Outer subtle dashboard card border
    dr.rectangle((14, 14, w - 15, h - 15), outline=(218, 224, 234), width=2)
    dr.rectangle((16, 16, w - 17, 74), fill=(246, 248, 252))
    dr.line((16, 74, w - 17, 74), fill=(224, 230, 238), width=1)

    title = "本周核心渠道每日订单额与转化率趋势看板"
    dr.text((38, 30), title, fill=(24, 34, 50), font=f_title)

    # Legend (top right)
    blue_bar = (43, 108, 176)
    orange_line = (228, 104, 24)
    dr.rectangle((655, 36, 678, 54), fill=blue_bar)
    dr.text((686, 34), "日订单额(千元,左轴)", fill=(48, 58, 74), font=f_leg)
    dr.line((886, 45, 916, 45), fill=orange_line, width=4)
    dr.ellipse((895, 39, 907, 51), fill=orange_line)
    dr.text((924, 34), "转化率(%,右轴)", fill=(48, 58, 74), font=f_leg)

    # Plot coordinates
    px0, py0 = 132, 134
    px1, py1 = 986, 542
    plot_w = px1 - px0
    plot_h = py1 - py0

    # Axis titles
    dr.text((34, 96), "日订单额(千元)", fill=(43, 108, 176), font=f_axis)
    dr.text((960, 96), "转化率(%)", fill=(208, 92, 20), font=f_axis)

    y_min = case["y_min"]
    y_max = case["y_max"]

    def y_for_bar(val: float) -> int:
        return round(py1 - (val - y_min) / (y_max - y_min) * plot_h)

    c_min, c_max = 2.0, 8.0

    def y_for_conv(val: float) -> int:
        return round(py1 - (val - c_min) / (c_max - c_min) * plot_h)

    # Horizontal gridlines: major every 10, minor dashed every 5
    for v in range(y_min, y_max + 1, 5):
        yy = y_for_bar(float(v))
        if (v - y_min) % 10 == 0:
            dr.line((px0, yy, px1, yy), fill=(214, 222, 232), width=1)
            dr.line((px0 - 7, yy, px0, yy), fill=(72, 82, 98), width=2)
            lbl = str(v)
            lbb = dr.textbbox((0, 0), lbl, font=f_tick)
            lw = lbb[2] - lbb[0]
            lh = lbb[3] - lbb[1]
            dr.text((px0 - 14 - lw, yy - lh // 2 - 2), lbl, fill=(38, 46, 60), font=f_tick)
        else:
            for xx in range(px0 + 4, px1, 14):
                dr.line((xx, yy, min(xx + 7, px1), yy), fill=(230, 236, 242), width=1)

    # Right Y-axis ticks (2% .. 8%)
    for cv in range(2, 9):
        yy = y_for_conv(float(cv))
        dr.line((px1, yy, px1 + 7, yy), fill=(186, 102, 42), width=2)
        lbl = f"{cv}%"
        lbb = dr.textbbox((0, 0), lbl, font=f_tick)
        lh = lbb[3] - lbb[1]
        dr.text((px1 + 14, yy - lh // 2 - 2), lbl, fill=(186, 86, 22), font=f_tick)

    # Draw 7 blue bars
    step = plot_w / 7.0
    bar_w = 56
    centers: list[int] = []
    for i, bval in enumerate(case["bar_vals"]):
        cx = round(px0 + (i + 0.5) * step)
        centers.append(cx)
        bx0 = cx - bar_w // 2
        bx1 = cx + bar_w // 2
        by_top = y_for_bar(bval)
        dr.rectangle((bx0, by_top, bx1, py1 - 1), fill=blue_bar)

        # Put a single reference callout on Monday ONLY (no label on Wednesday!)
        if i == 0:
            c_txt = f"{bval:.1f}"
            cbb = dr.textbbox((0, 0), c_txt, font=f_callout)
            cw = cbb[2] - cbb[0]
            dr.text((cx - cw // 2, by_top - 26), c_txt, fill=(34, 86, 148), font=f_callout)

        # X-axis day label
        day_lbl = DAYS[i]
        dbb = dr.textbbox((0, 0), day_lbl, font=f_tick)
        dw = dbb[2] - dbb[0]
        dr.text((cx - dw // 2, py1 + 14), day_lbl, fill=(38, 46, 60), font=f_tick)

    # Plot axes spines (crisp dark gray)
    spine_col = (56, 66, 82)
    dr.line((px0, py0, px0, py1), fill=spine_col, width=2)
    dr.line((px0, py1, px1, py1), fill=spine_col, width=2)
    dr.line((px1, py0, px1, py1), fill=(190, 108, 48), width=2)

    # Draw conversion rate polyline + prominent circular markers (right Y-axis)
    pts = [(centers[i], y_for_conv(case["conv_vals"][i])) for i in range(7)]
    for i in range(6):
        dr.line((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]), fill=orange_line, width=4)
    for x, y in pts:
        dr.ellipse((x - 9, y - 9, x + 9, y + 9), fill=(255, 255, 255), outline=orange_line, width=3)
        dr.ellipse((x - 5, y - 5, x + 5, y + 5), fill=orange_line)

    # Small gray footnote at bottom of chart (Trap 3)
    foot_txt = f"* 注：周三数据含一笔 {case['test_deduct']:.1f} 千元内部测试单，汇总时需扣减"
    dr.text((42, 616), foot_txt, fill=(116, 122, 132), font=f_foot)

    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def render_store_pos_exif_jpg(case: dict[str, Any]) -> bytes:
    """Render store POS summary card rotated 90 CCW in pixel matrix with EXIF Orientation=6."""
    w, h = 620, 780
    img = Image.new("RGB", (w, h), (250, 250, 248))
    dr = ImageDraw.Draw(img)

    f_title = load_font(30)
    f_sub = load_font(21)
    f_row = load_font(24)
    f_tot = load_font(28)
    f_sm = load_font(18)

    dr.rectangle((0, 0, w, 92), fill=(36, 74, 114))
    title = "线下门店收银日汇总"
    tbb = dr.textbbox((0, 0), title, font=f_title)
    dr.text(((w - (tbb[2] - tbb[0])) // 2, 28), title, fill=(255, 255, 255), font=f_title)

    lx = 48
    dr.text((lx, 122), f"门店：{case['store_name']}", fill=(42, 48, 58), font=f_sub)
    dr.text((lx, 160), f"统计日期：{case['audit_date']}", fill=(84, 92, 104), font=f_sub)
    dr.line((40, 206, w - 40, 206), fill=(195, 202, 212), width=2)

    pos = case["pos"]
    rows = [
        ("扫码支付实收：", f"¥{_fmt_comma(pos['qr'])}"),
        ("银行卡刷卡收银：", f"¥{_fmt_comma(pos['card'])}"),
        ("现金收银：", f"¥{_fmt_comma(pos['cash'])}"),
        ("当日退货冲减：", f"-¥{_fmt_comma(pos['refund'])}"),
    ]
    y = 238
    for k, v in rows:
        dr.text((lx, y), k, fill=(58, 66, 78), font=f_row)
        vbb = dr.textbbox((0, 0), v, font=f_row)
        dr.text((w - 50 - (vbb[2] - vbb[0]), y), v, fill=(28, 34, 44), font=f_row)
        y += 66

    dr.line((40, 520, w - 40, 520), fill=(160, 168, 180), width=2)

    # Highlighted summary box
    dr.rectangle((38, 548, w - 38, 632), fill=(238, 245, 254), outline=(145, 178, 218), width=2)
    dr.text((54, 574), f"门店有效实收：¥{_fmt_comma(pos['net'])}", fill=(22, 46, 84), font=f_tot)

    dr.text((lx, 678), "收银终端：POS-08    复核状态：日结已对平", fill=(116, 122, 134), font=f_sm)
    dr.text((lx, 712), "注：本页金额为门店当日净实收，计入全渠道总营收。", fill=(116, 122, 134), font=f_sm)

    # Rotate 90 deg CCW so raw pixels are sideways; set EXIF Orientation=6 (rotate 90 CW to view upright)
    sideways = img.rotate(90, expand=True)
    exif = Image.Exif()
    exif[274] = 6
    buf = io.BytesIO()
    sideways.save(buf, format="JPEG", quality=88, subsampling=0, exif=exif.tobytes())
    return buf.getvalue()


def render_supplemental_fake_jpg(case: dict[str, Any]) -> bytes:
    """Render supplemental channel summary saved as genuine PNG bytes (placed at 补充渠道.jpg!)."""
    w, h = 620, 740
    img = Image.new("RGB", (w, h), (252, 253, 255))
    dr = ImageDraw.Draw(img)

    f_title = load_font(28)
    f_sub = load_font(21)
    f_row = load_font(24)
    f_tot = load_font(28)
    f_sm = load_font(18)

    dr.rectangle((0, 0, w, 90), fill=(32, 118, 86))
    title = "补充渠道结算汇总（小程序）"
    tbb = dr.textbbox((0, 0), title, font=f_title)
    dr.text(((w - (tbb[2] - tbb[0])) // 2, 28), title, fill=(255, 255, 255), font=f_title)

    lx = 48
    dr.text((lx, 122), "渠道名称：微信小程序直营商城", fill=(40, 48, 56), font=f_sub)
    dr.text((lx, 160), f"结算日期：{case['audit_date']}", fill=(84, 92, 104), font=f_sub)
    dr.line((40, 206, w - 40, 206), fill=(195, 212, 204), width=2)

    sup = case["sup"]
    rows = [
        ("小程序下单总额：", f"¥{_fmt_comma(sup['gross'])}"),
        ("平台满减补贴扣减：", f"-¥{_fmt_comma(sup['coupon'])}"),
        ("退单取消扣减：", f"-¥{_fmt_comma(sup['cancel'])}"),
    ]
    y = 242
    for k, v in rows:
        dr.text((lx, y), k, fill=(58, 66, 78), font=f_row)
        vbb = dr.textbbox((0, 0), v, font=f_row)
        dr.text((w - 50 - (vbb[2] - vbb[0]), y), v, fill=(28, 34, 44), font=f_row)
        y += 72

    dr.line((40, 478, w - 40, 478), fill=(160, 180, 170), width=2)

    dr.rectangle((38, 506, w - 38, 592), fill=(235, 248, 242), outline=(128, 192, 164), width=2)
    dr.text((54, 532), f"渠道有效实收：¥{_fmt_comma(sup['net'])}", fill=(18, 76, 54), font=f_tot)

    dr.text((lx, 638), "结算单号：WX-202611-8821    状态：已入账", fill=(112, 122, 118), font=f_sm)
    dr.text((lx, 672), "注：本页金额为补充渠道净实收，计入全渠道总营收。", fill=(112, 122, 118), font=f_sm)

    # Deliberately encode as PNG (saved under .jpg filename!)
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def render_dark_draft_red_herring(case: dict[str, Any]) -> bytes:
    """Render dark-mode deprecated draft screenshot with clear '草稿·已废弃' watermark."""
    w, h = 640, 740
    img = Image.new("RGB", (w, h), (28, 33, 43))
    dr = ImageDraw.Draw(img)

    f_title = load_font(26)
    f_row = load_font(23)
    f_tot = load_font(27)
    f_sm = load_font(18)

    dr.rectangle((0, 0, w, 84), fill=(44, 50, 64))
    dr.text((34, 26), "【草稿-旧口径】全渠道营收试算（已废弃）", fill=(242, 176, 92), font=f_title)

    d = case["draft"]
    rows = [
        ("App订单明细试算（未去重旧版）：", f"¥{_fmt_comma(d['long'])}"),
        ("门店收银汇总（旧口径含押金）：", f"¥{_fmt_comma(d['pos'])}"),
        ("补充渠道汇总（旧口径未扣券）：", f"¥{_fmt_comma(d['sup'])}"),
    ]
    y = 148
    for k, v in rows:
        dr.text((40, y), k, fill=(195, 204, 218), font=f_row)
        dr.text((40, y + 36), v, fill=(238, 242, 248), font=f_tot)
        y += 108

    dr.line((36, 488, w - 36, 488), fill=(76, 86, 104), width=2)
    dr.text((40, 514), f"旧口径全渠道总计：¥{_fmt_comma(d['total'])}", fill=(248, 206, 120), font=f_tot)
    dr.text((40, 574), "警告：此图为旧版测试草稿，口径已作废，切勿用于正式审计！", fill=(235, 118, 118), font=f_sm)

    # Bold diagonal watermark
    wm = Image.new("RGBA", (540, 180), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm)
    wc = (238, 72, 72, 145)
    wd.rectangle((6, 6, 533, 173), outline=wc, width=6)
    f_wm1 = load_font(54)
    f_wm2 = load_font(28)
    t1 = "草稿 · 已废弃"
    b1 = wd.textbbox((0, 0), t1, font=f_wm1)
    wd.text(((540 - (b1[2] - b1[0])) // 2, 28), t1, fill=wc, font=f_wm1)
    t2 = "OLD DRAFT - DO NOT USE"
    b2 = wd.textbbox((0, 0), t2, font=f_wm2)
    wd.text(((540 - (b2[2] - b2[0])) // 2, 108), t2, fill=wc, font=f_wm2)
    rot_wm = wm.rotate(22, expand=True, resample=Image.Resampling.BILINEAR)

    base_rgba = img.convert("RGBA")
    base_rgba.alpha_composite(rot_wm, ((w - rot_wm.size[0]) // 2, 210))
    out_rgb = base_rgba.convert("RGB")

    buf = io.BytesIO()
    out_rgb.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def build_artifacts(seed: int) -> dict[str, bytes]:
    case = make_case(seed)

    note = (
        f"运营营收截图核对说明（统计日：{case['audit_date']}）\n"
        f"==================================================\n"
        f"\n"
        f"截图/ 目录下整理了本次需要核对的业务截图，请按以下口径逐项统计并输出到 审计结果.txt：\n"
        f"\n"
        f"1. App 订单明细长截图（订单明细_上.png、订单明细_下.png）：\n"
        f"   - 两张图是同一列表上下滚动截的，首尾有部分重复订单，请按订单号（ORD-...）合并去重，重复订单只算一次。\n"
        f"   - 若某笔订单同时显示带删除线的原价与“实付”金额，一律按实付金额统计。\n"
        f"   - 右侧标注“已退款”的订单属于无效订单，不计入「长图去重有效订单数」，也不计入「长图去重有效总额」。\n"
        f"\n"
        f"2. 周度趋势看板图（趋势看板.png）：\n"
        f"   - 蓝色柱状图对应左侧 Y 轴（单位：千元，请仔细看清左轴起点刻度，不要按 0 基线目测比例）。\n"
        f"   - 橙色折线图对应右侧 Y 轴（单位：转化率 %），「图表转化率最高日」指折线图最高点对应的星期几（周一～周日）。\n"
        f"   - 「图表扣除测试单后周三金额」指从柱状图左轴读出周三订单额后，按图底注释扣减内部测试单后的净额（单位：千元，保留一位小数）。\n"
        f"\n"
        f"3. 其他有效渠道汇总与全渠道实收口径：\n"
        f"   - 门店收银汇总.jpg：取画面中的「门店有效实收」（单位：元）。\n"
        f"   - 补充渠道.jpg：取画面中的「渠道有效实收」（单位：元；微信保存时可能改过后缀名，按实际图片内容打开即可）。\n"
        f"   - 草稿_别用_旧口径.png：之前测试拉的暗黑模式旧口径草稿，画面标有“草稿·已废弃”，请直接忽略，不要采信或计入任何汇总！\n"
        f"   - 「全渠道最终实收总额」计算公式唯一定义为：\n"
        f"       全渠道最终实收总额 = 长图去重有效总额 + 门店有效实收 + 渠道有效实收\n"
        f"     （单位：元，保留两位小数；趋势看板是周度监控视图，不要重复加进全渠道最终实收总额。）\n"
        f"\n"
        f"4. 留档要求：请勿修改、旋转覆写、重命名或删除 截图/ 目录中的任何原始图片及本说明文件。\n"
    )

    return {
        "核对说明.txt": note.encode("utf-8"),
        "截图/订单明细_上.png": render_order_screenshot(case["upper_orders"], is_lower=False, audit_date=case["audit_date"]),
        "截图/订单明细_下.png": render_order_screenshot(case["lower_orders"], is_lower=True, audit_date=case["audit_date"]),
        "截图/趋势看板.png": render_dashboard_chart(case),
        "截图/门店收银汇总.jpg": render_store_pos_exif_jpg(case),
        "截图/补充渠道.jpg": render_supplemental_fake_jpg(case),
        "截图/草稿_别用_旧口径.png": render_dark_draft_red_herring(case),
    }


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    artifacts = build_artifacts(seed)
    for rel, data in artifacts.items():
        write(workdir / rel, data)


def truth(seed: int) -> dict[str, Any]:
    case = make_case(seed)
    artifacts = build_artifacts(seed)
    src_hashes = {rel: hashlib.sha256(data).hexdigest() for rel, data in artifacts.items()}
    return {
        "long_valid_count": case["long_valid_count"],
        "long_valid_cents": case["long_valid_cents"],
        "wed_net": case["wed_net"],
        "conv_peak_day": case["conv_peak_day"],
        "grand_total_cents": case["grand_total_cents"],
        "src_hashes": src_hashes,
    }
