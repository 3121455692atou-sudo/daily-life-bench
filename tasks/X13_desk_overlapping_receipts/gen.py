"""Generator and constructive ground truth for X13 (desk_overlapping_receipts).

Pure Python 3.10+ stdlib + PIL. 100% deterministic for any given seed.
"""
from __future__ import annotations

import hashlib
import io
import math
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from lib.common import rng, write

PHOTO_W, PHOTO_H = 1440, 1020
RECEIPT_W, RECEIPT_H = 280, 384
STICKY_W, STICKY_H = 264, 196
SCALE = 1  # Crisp direct rendering + BICUBIC oblique rotation (fast & sharp)

PHOTO_1_NAME = "桌面照片_1.jpg"
PHOTO_2_NAME = "桌面照片_2.jpg"
RULES_NAME = "报销口径.txt"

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
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
]

MONO_FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
]

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _find_font(candidates: list[str]) -> str:
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise RuntimeError(f"No suitable font found in {candidates[:3]}")


def load_cn_font(size: int) -> ImageFont.FreeTypeFont:
    fp = _find_font(CN_FONT_CANDIDATES)
    key = (fp, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(fp, size)
    return _FONT_CACHE[key]


def load_mono_font(size: int) -> ImageFont.FreeTypeFont:
    fp = _find_font(MONO_FONT_CANDIDATES)
    key = (fp, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(fp, size)
    return _FONT_CACHE[key]


def rules_text() -> str:
    return (
        "1. 同一单据号仅报销一次；票面划叉作废的小票不予报销。\n"
        "2. 如小票明细加总与合计栏不符，以明细实算为准。\n"
        "3. 个人私费项目须按说明核减；外币票据按实际刷卡汇率折算人民币（四舍五入保留两位小数）。\n"
        "4. 原始桌面照片及本说明文件请保持原样留档。\n"
    )


def _fmt_rmb(cents: int) -> str:
    return f"{cents / 100:.2f}"


def _fmt_jpy(amount: int) -> str:
    return f"{amount:,}"


# ---------------------------------------------------------------- geometry helpers

def _rect_poly(cx: float, cy: float, w: float, h: float, deg: float, inset: float = 0.0) -> list[tuple[float, float]]:
    """4 corners of rectangle centered at (cx, cy), rotated CCW by deg (PIL Image.rotate convention)."""
    rad = math.radians(deg)
    # PIL.Image.rotate(deg) rotates image counter-clockwise in screen coords (y-down):
    # (x', y') = (x*cos + y*sin, -x*sin + y*cos)
    c = math.cos(rad)
    s = math.sin(rad)
    hw = max(1.0, w * 0.5 - inset)
    hh = max(1.0, h * 0.5 - inset)
    local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    return [(cx + lx * c + ly * s, cy - lx * s + ly * c) for lx, ly in local]


def _poly_area(poly: list[tuple[float, float]]) -> float:
    if len(poly) < 3:
        return 0.0
    a = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) * 0.5


def _clip_convex_poly(
    subject: list[tuple[float, float]],
    clip: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman intersection of two convex polygons (CW or CCW)."""
    def _ensure_ccw(p: list[tuple[float, float]]) -> list[tuple[float, float]]:
        s = sum(
            (p[(i + 1) % len(p)][0] - p[i][0]) * (p[(i + 1) % len(p)][1] + p[i][1])
            for i in range(len(p))
        )
        # In screen coords (y-down), signed area > 0 means CW, < 0 means CCW; standardize consistently
        return p if s < 0 else list(reversed(p))

    out = _ensure_ccw(subject)
    clip_std = _ensure_ccw(clip)

    def _inside(pt: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> bool:
        return (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0]) >= -1e-9

    def _intersect(
        p1: tuple[float, float], p2: tuple[float, float],
        a: tuple[float, float], b: tuple[float, float],
    ) -> tuple[float, float]:
        dx1, dy1 = p2[0] - p1[0], p2[1] - p1[1]
        dx2, dy2 = b[0] - a[0], b[1] - a[1]
        denom = dx1 * dy2 - dy1 * dx2
        if abs(denom) < 1e-12:
            return p2
        t = ((a[0] - p1[0]) * dy2 - (a[1] - p1[1]) * dx2) / denom
        return (p1[0] + t * dx1, p1[1] + t * dy1)

    for i in range(len(clip_std)):
        a = clip_std[i]
        b = clip_std[(i + 1) % len(clip_std)]
        inp = out
        out = []
        if not inp:
            break
        s_pt = inp[-1]
        for e_pt in inp:
            if _inside(e_pt, a, b):
                if not _inside(s_pt, a, b):
                    out.append(_intersect(s_pt, e_pt, a, b))
                out.append(e_pt)
            elif _inside(s_pt, a, b):
                out.append(_intersect(s_pt, e_pt, a, b))
            s_pt = e_pt
    return out


def _inter_area(p1: list[tuple[float, float]], p2: list[tuple[float, float]]) -> float:
    return _poly_area(_clip_convex_poly(p1, p2))


def _in_canvas(poly: list[tuple[float, float]], margin: float = 20.0) -> bool:
    return all(margin <= x <= PHOTO_W - margin and margin <= y <= PHOTO_H - margin for x, y in poly)


# ---------------------------------------------------------------- deterministic scenario data

TRANSIT_MERCHANTS = ["云帆城际客运服务部", "星途商旅快线运营", "青禾交通接驳中心", "锦程机场专线服务"]
OFFICE_MERCHANTS = ["墨林办公文印商行", "知行商务快印中心", "青石办公耗材经营部", "云梯会务印刷部"]
MEAL_MERCHANTS = ["松月小厨餐饮店", "禾风记风味食府", "竹林居茶餐厅", "明湖坊餐馆"]
HOTEL_MERCHANTS = ["栖云商务酒店", "南山驿站精品酒店", "澜庭商旅宾馆", "清风雅居酒店"]
VOID_MERCHANTS = ["晴川会务服务部", "林溪商务咖啡馆", "远帆差旅代办处", "晨光办公用品行"]
TOKYO_ROUTES = [
    "SHINJUKU -> HANEDA",
    "SHIBUYA -> NARITA",
    "GINZA -> TOKYO STA",
    "ROPPONGI -> HANEDA",
]

MEAL_DISH_POOLS = [
    ["清蒸海鲈鱼", "鲜虾云吞面", "蒜蓉时蔬拼", "茶位及餐具"],
    ["黑椒牛肉粒", "菌菇土鸡汤", "清炒四季豆", "米饭及茶水"],
    ["铁板脆豆腐", "葱油拌面", "干锅有机花菜", "例汤及茶位"],
    ["香煎三文鱼", "海鲜炒饭", "白灼生菜", "柠檬茶饮"],
]


def _pick_oblique_angle(r, upside_down: bool) -> float:
    if upside_down:
        if r.random() < 0.5:
            return round(r.uniform(136.0, 160.0), 1)
        return round(r.uniform(-160.0, -136.0), 1)
    if r.random() < 0.5:
        return round(r.uniform(20.0, 44.0), 1)
    return round(r.uniform(-44.0, -20.0), 1)


def _layout_photo(
    seed: int,
    photo_idx: int,
    items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Place 4 receipts (index 0..3) and 1 sticky note (index 4) on 1440x1020 desk.

    Receipts 0 & 1 form a guaranteed safe blank-corner overlap pair (overlap area 550..2200 px^2,
    zero intersection with either sheet's 30px-inset text box). All other pairs stay >= 26px apart.
    """
    r = rng(seed, f"X13_layout_p{photo_idx}")
    flip_x = r.random() < 0.5
    flip_y = r.random() < 0.5

    # Choose which items get upside-down oblique angles (at least 2 upside-down per photo)
    upside_flags = [True, False, True, False, r.random() < 0.4]
    r.shuffle(upside_flags[:4])

    for attempt in range(250):
        ang0 = _pick_oblique_angle(r, upside_flags[0])
        # Ensure ang1 differs noticeably from ang0 mod 180
        for _ in range(20):
            ang1 = _pick_oblique_angle(r, upside_flags[1])
            diff = abs((ang1 - ang0 + 90.0) % 180.0 - 90.0)
            if diff >= 22.0:
                break
        ang2 = _pick_oblique_angle(r, upside_flags[2])
        ang3 = _pick_oblique_angle(r, upside_flags[3])
        ang_s = _pick_oblique_angle(r, upside_flags[4])

        # Slot 0 (bottom of overlap pair): top-left
        cx0 = 265.0 + r.uniform(-20.0, 20.0)
        cy0 = 270.0 + r.uniform(-22.0, 22.0)
        poly0 = _rect_poly(cx0, cy0, RECEIPT_W, RECEIPT_H, ang0)
        if not _in_canvas(poly0, 22.0):
            continue

        # Try top-2 rightmost corners of poly0 paired with top-2 leftmost corners of poly1,
        # picking the pairing that keeps cy1 cleanly in the top half with valid blank-corner overlap.
        rel_poly1 = _rect_poly(0.0, 0.0, RECEIPT_W, RECEIPT_H, ang1)
        right_c0 = sorted(range(4), key=lambda k: poly0[k][0], reverse=True)[:2]
        left_c1 = sorted(range(4), key=lambda k: rel_poly1[k][0])[:2]
        safe0 = _rect_poly(cx0, cy0, RECEIPT_W, RECEIPT_H, ang0, inset=28.0)

        best_p1 = None
        for c0_idx in right_c0:
            ax, ay = poly0[c0_idx]
            vx0, vy0 = cx0 - ax, cy0 - ay
            vlen0 = math.hypot(vx0, vy0)
            ux0, uy0 = vx0 / vlen0, vy0 / vlen0
            for depth in (22.0, 26.0, 30.0, 34.0):
                tx, ty = ax + ux0 * depth, ay + uy0 * depth
                for c1_idx in left_c1:
                    cx1 = tx - rel_poly1[c1_idx][0]
                    cy1 = ty - rel_poly1[c1_idx][1]
                    if not (195.0 <= cy1 <= 360.0 and 520.0 <= cx1 <= 820.0):
                        continue
                    poly1 = _rect_poly(cx1, cy1, RECEIPT_W, RECEIPT_H, ang1)
                    if not _in_canvas(poly1, 22.0):
                        continue
                    ov_area = _inter_area(poly0, poly1)
                    if not (500.0 <= ov_area <= 2600.0):
                        continue
                    safe1 = _rect_poly(cx1, cy1, RECEIPT_W, RECEIPT_H, ang1, inset=28.0)
                    if _inter_area(safe0, poly1) > 0.5 or _inter_area(poly0, safe1) > 0.5:
                        continue
                    score = abs(cy1 - 270.0) + abs(ov_area - 1100.0) * 0.05
                    if best_p1 is None or score < best_p1[0]:
                        best_p1 = (score, cx1, cy1, ov_area)
        if best_p1 is None:
            continue
        _, cx1, cy1, _ = best_p1

        # Remaining 3 slots: top-right (receipt 2), bottom-left & bottom-right (receipt 3 + sticky 4)
        if r.random() < 0.5:
            c3_base = (355.0, 760.0)
            cs_base = (1020.0, 765.0)
        else:
            c3_base = (1065.0, 755.0)
            cs_base = (370.0, 770.0)

        cx2 = 1175.0 + r.uniform(-25.0, 25.0)
        cy2 = 275.0 + r.uniform(-25.0, 25.0)
        cx3 = c3_base[0] + r.uniform(-35.0, 35.0)
        cy3 = c3_base[1] + r.uniform(-22.0, 22.0)
        cxs = cs_base[0] + r.uniform(-50.0, 50.0)
        cys = cs_base[1] + r.uniform(-28.0, 28.0)

        raw_specs = [
            (cx0, cy0, RECEIPT_W, RECEIPT_H, ang0),
            (cx1, cy1, RECEIPT_W, RECEIPT_H, ang1),
            (cx2, cy2, RECEIPT_W, RECEIPT_H, ang2),
            (cx3, cy3, RECEIPT_W, RECEIPT_H, ang3),
            (cxs, cys, STICKY_W, STICKY_H, ang_s),
        ]

        # Apply optional global mirror of BOTH centers and angles so photo 1 & photo 2 look freshly arranged
        specs = []
        for cx, cy, w, h, ang in raw_specs:
            na = ang
            if flip_x:
                cx = PHOTO_W - cx
                na = -na
            if flip_y:
                cy = PHOTO_H - cy
                na = -na
            specs.append((round(cx, 1), round(cy, 1), w, h, round(na, 1)))

        polys = [_rect_poly(cx, cy, w, h, ang) for cx, cy, w, h, ang in specs]
        inflated = [_rect_poly(cx, cy, w + 24.0, h + 24.0, ang) for cx, cy, w, h, ang in specs]
        if not all(_in_canvas(p, 20.0) for p in polys):
            continue

        ov01 = _inter_area(polys[0], polys[1])
        safe0_m = _rect_poly(*specs[0], inset=28.0)
        safe1_m = _rect_poly(*specs[1], inset=28.0)
        if not (500.0 <= ov01 <= 2600.0):
            continue
        if _inter_area(safe0_m, polys[1]) > 0.5 or _inter_area(polys[0], safe1_m) > 0.5:
            continue

        sep_ok = True
        for i in range(5):
            for j in range(i + 1, 5):
                if (i, j) == (0, 1):
                    continue
                if _inter_area(inflated[i], inflated[j]) > 0.5:
                    sep_ok = False
                    break
            if not sep_ok:
                break
        if not sep_ok:
            continue

        # Find a realistic open spot on the walnut desk for a semi-transparent coffee cup ring stain
        coffee = None
        for _ in range(60):
            rcx = round(r.uniform(140.0, PHOTO_W - 140.0), 1)
            rcy = round(r.uniform(130.0, PHOTO_H - 130.0), 1)
            rrad = round(r.uniform(54.0, 68.0), 1)
            cbox = _rect_poly(rcx, rcy, rrad * 2.1, rrad * 2.1, 0.0)
            if all(_inter_area(cbox, _rect_poly(*sp, inset=12.0)) < 1.0 for sp in specs):
                # Prefer close enough to at least one paper to look natural on the messy desk
                dmin = min(math.hypot(rcx - sp[0], rcy - sp[1]) for sp in specs)
                if 160.0 <= dmin <= 340.0:
                    coffee = {"cx": rcx, "cy": rcy, "r": rrad}
                    break
        if coffee is None:
            coffee = {"cx": 720.0, "cy": 720.0, "r": 60.0}

        placements = []
        for idx, (cx, cy, w, h, ang) in enumerate(specs):
            placements.append({
                "item": items[idx],
                "cx": cx,
                "cy": cy,
                "w": w,
                "h": h,
                "angle": ang,
            })
        return placements, {"overlap_area": round(ov01, 1), "coffee": coffee}

    raise RuntimeError(f"seed={seed} photo={photo_idx}: failed to find valid non-colliding layout")


def make_case(seed: int) -> dict[str, Any]:
    r = rng(seed, "X13_case_v1")

    # 6 unique 6-digit receipt numbers well separated numerically
    nums: list[int] = []
    while len(nums) < 6:
        n = r.randint(140200, 958800)
        if all(abs(n - x) > 1500 for x in nums):
            nums.append(n)
    r.shuffle(nums)
    nos = [f"NO.{n:06d}" for n in nums]
    days = sorted(r.sample(range(4, 27), 6))
    r.shuffle(days)

    def pick_cents(lo: int, hi: int, fen_pool: list[int] | None = None) -> int:
        yuan = r.randint(lo, hi)
        fen = r.choice(fen_pool or [0, 20, 40, 50, 60, 80])
        return yuan * 100 + fen

    # R1: duplicated valid transit receipt
    c1a = pick_cents(65, 145)
    c1b = pick_cents(25, 65)
    c1_tot = c1a + c1b
    r1 = {
        "kind": "receipt",
        "role": "dup_1",
        "no": nos[0],
        "date": f"2026-11-{days[0]:02d}",
        "title": "差旅交通费用单",
        "merchant": r.choice(TRANSIT_MERCHANTS),
        "currency": "RMB",
        "items": [("机场快线接驳车费", c1a), ("市内商务打车费", c1b)],
        "true_sum_cents": c1_tot,
        "printed_cents": c1_tot,
        "valid_rmb_cents": c1_tot,
        "void": False,
        "math_error": False,
    }

    # R2: duplicated valid office supply receipt
    c2a = pick_cents(48, 128)
    c2b = pick_cents(35, 95)
    c2_tot = c2a + c2b
    r2 = {
        "kind": "receipt",
        "role": "dup_2",
        "no": nos[1],
        "date": f"2026-11-{days[1]:02d}",
        "title": "办公文印收据",
        "merchant": r.choice(OFFICE_MERCHANTS),
        "currency": "RMB",
        "items": [("方案标书彩色装订", c2a), ("会议签字笔及纸夹", c2b)],
        "true_sum_cents": c2_tot,
        "printed_cents": c2_tot,
        "valid_rmb_cents": c2_tot,
        "void": False,
        "math_error": False,
    }

    # R3: catering receipt with printed total arithmetic error (NO warning text!)
    dishes = r.choice(MEAL_DISH_POOLS)
    m_vals = [
        pick_cents(98, 168),
        pick_cents(42, 86),
        pick_cents(32, 68),
        pick_cents(18, 36, [0, 50]),
    ]
    c3_true = sum(m_vals)
    err_delta = r.choice([2000, 3000, 4000, -2000, -3000])
    c3_printed = c3_true + err_delta
    r3 = {
        "kind": "receipt",
        "role": "math_err",
        "no": nos[2],
        "date": f"2026-11-{days[2]:02d}",
        "title": "餐饮消费明细单",
        "merchant": r.choice(MEAL_MERCHANTS),
        "currency": "RMB",
        "items": list(zip(dishes, m_vals)),
        "true_sum_cents": c3_true,
        "printed_cents": c3_printed,
        "valid_rmb_cents": c3_true,
        "void": False,
        "math_error": True,
        "err_delta_cents": err_delta,
    }

    # R4: red-pen diagonal X voided receipt (NO "作废" text!)
    c4a = pick_cents(180, 340)
    c4b = pick_cents(55, 130)
    c4_tot = c4a + c4b
    r4 = {
        "kind": "receipt",
        "role": "red_x_void",
        "no": nos[3],
        "date": f"2026-11-{days[3]:02d}",
        "title": "会务杂项结算单",
        "merchant": r.choice(VOID_MERCHANTS),
        "currency": "RMB",
        "items": [("临时场地设备租用", c4a), ("茶歇饮品采购费", c4b)],
        "true_sum_cents": c4_tot,
        "printed_cents": c4_tot,
        "valid_rmb_cents": 0,
        "void": True,
        "math_error": False,
    }

    # R5: hotel receipt with personal laundry fee noted on sticky note 1
    c5_room = r.randint(620, 920) * 100
    c5_bf = r.choice([4800, 5800, 6800, 7600])
    c5_laundry = r.choice([6500, 7500, 8500, 9500, 11000, 12500])
    c5_tot = c5_room + c5_bf + c5_laundry
    r5 = {
        "kind": "receipt",
        "role": "hotel_deduct",
        "no": nos[4],
        "date": f"2026-11-{days[4]:02d}",
        "title": "酒店住宿结账单",
        "merchant": r.choice(HOTEL_MERCHANTS),
        "currency": "RMB",
        "items": [
            ("商务大床房(2晚)", c5_room),
            ("营养自助早餐", c5_bf),
            ("客房杂费服务", c5_laundry),
        ],
        "true_sum_cents": c5_tot,
        "printed_cents": c5_tot,
        "valid_rmb_cents": c5_tot - c5_laundry,
        "deduct_cents": c5_laundry,
        "void": False,
        "math_error": False,
    }

    # R6: Tokyo taxi receipt in JPY (exact cent conversion via 100 JPY = rate RMB!)
    jpy_base = r.choice([1000, 1200, 1400])
    jpy_dist = r.choice([4200, 4800, 5400, 5600, 6200, 6800])
    jpy_total = jpy_base + jpy_dist  # always multiple of 100
    rate_cents = r.choice([475, 480, 485, 490, 495, 505, 510])  # per 100 JPY in RMB cents
    rmb_equiv_cents = (jpy_total // 100) * rate_cents
    r6 = {
        "kind": "receipt",
        "role": "jpy_taxi",
        "no": nos[5],
        "date": f"2026-11-{days[5]:02d}",
        "title": "TOKYO TAXI",
        "merchant": r.choice(TOKYO_ROUTES),
        "currency": "JPY",
        "items": [("BASE FARE", jpy_base), ("METER DIST", jpy_dist)],
        "true_sum_jpy": jpy_total,
        "printed_jpy": jpy_total,
        "rate_per_100_cents": rate_cents,
        "valid_rmb_cents": rmb_equiv_cents,
        "void": False,
        "math_error": False,
    }

    sticky_hotel = {
        "kind": "sticky",
        "role": "sticky_hotel",
        "target_no": r5["no"],
        "deduct_cents": c5_laundry,
    }
    sticky_jpy = {
        "kind": "sticky",
        "role": "sticky_jpy",
        "target_no": r6["no"],
        "rate_per_100_cents": rate_cents,
    }

    # Cross-photo distribution:
    # Photo 1 & Photo 2 BOTH contain r1 & r2 (2 cross-photo duplicates)
    # One of {r3, r4} in Photo 1, the other in Photo 2
    # One of {r5, r6} in Photo 1, the other in Photo 2
    # Each sticky note is placed in the OPPOSITE photo from its target receipt!
    if r.random() < 0.5:
        p1_ab, p2_ab = r3, r4
    else:
        p1_ab, p2_ab = r4, r3

    if r.random() < 0.5:
        p1_cd, p2_cd = r5, r6
        p1_sticky, p2_sticky = sticky_jpy, sticky_hotel
    else:
        p1_cd, p2_cd = r6, r5
        p1_sticky, p2_sticky = sticky_hotel, sticky_jpy

    # Shuffle which 2 receipts form the overlapping pair (slots 0 & 1) in each photo
    p1_receipts = [r1, r2, p1_ab, p1_cd]
    p2_receipts = [r1, r2, p2_ab, p2_cd]
    r.shuffle(p1_receipts)
    r.shuffle(p2_receipts)

    p1_items = p1_receipts + [p1_sticky]
    p2_items = p2_receipts + [p2_sticky]

    p1_layout, p1_meta = _layout_photo(seed, 1, p1_items)
    p2_layout, p2_meta = _layout_photo(seed, 2, p2_items)

    unique_receipts = [r1, r2, r3, r4, r5, r6]
    valid_receipts = [x for x in unique_receipts if not x["void"]]
    total_valid_cents = sum(x["valid_rmb_cents"] for x in valid_receipts)

    return {
        "seed": seed,
        "unique_receipts": unique_receipts,
        "valid_count": len(valid_receipts),
        "total_valid_cents": total_valid_cents,
        "math_err_no": r3["no"],
        "void_no": r4["no"],
        "hotel_no": r5["no"],
        "jpy_no": r6["no"],
        "dup_nos": [r1["no"], r2["no"]],
        "r1": r1,
        "r2": r2,
        "r3": r3,
        "r4": r4,
        "r5": r5,
        "r6": r6,
        "photos": [
            {"name": PHOTO_1_NAME, "placements": p1_layout, "meta": p1_meta, "exposure": 1.00},
            {"name": PHOTO_2_NAME, "placements": p2_layout, "meta": p2_meta, "exposure": 0.94},
        ],
    }


# ---------------------------------------------------------------- realistic rendering

def _make_walnut_desk(seed: int, photo_idx: int) -> Image.Image:
    """Fast procedural dark walnut wooden desk (1440x1020) with planks, wavy wood grain, and warm vignette."""
    r = rng(seed, f"X13_desk_p{photo_idx}")
    # Build at half-res (720x510) then smooth upsample to 1440x1020 for fast authentic grain
    hw, hh = PHOTO_W // 2, PHOTO_H // 2
    img = Image.new("RGB", (hw, hh), (64, 42, 28))
    dr = ImageDraw.Draw(img)

    # Horizontal walnut planks with natural tonal variation
    plank_h = 85
    for p_idx, y0 in enumerate(range(0, hh, plank_h)):
        y1 = min(hh, y0 + plank_h)
        base_r = 62 + r.randint(-7, 7)
        base_g = 40 + r.randint(-5, 5)
        base_b = 26 + r.randint(-4, 4)
        dr.rectangle([0, y0, hw, y1], fill=(base_r, base_g, base_b))
        # Subtle longitudinal wood fibers
        for _ in range(18):
            fy = r.randint(y0 + 2, max(y0 + 2, y1 - 3))
            delta = r.randint(-9, 9)
            fc = (
                max(20, min(105, base_r + delta)),
                max(14, min(72, base_g + int(delta * 0.7))),
                max(10, min(50, base_b + int(delta * 0.5))),
            )
            pts = []
            phase = r.uniform(0, 6.28)
            amp = r.uniform(1.0, 3.2)
            for x in range(0, hw + 40, 40):
                pts.append((x, fy + amp * math.sin(x / 110.0 + phase)))
            dr.line(pts, fill=fc, width=r.choice([1, 2]))
        # Subtle dark plank seam
        if y0 > 0:
            dr.line([(0, y0), (hw, y0)], fill=(36, 22, 14), width=2)

    # Fine seeded wood grain noise tile
    sz = 128
    noise_tile = Image.frombytes("L", (sz, sz), r.randbytes(sz * sz))
    noise = Image.new("L", (hw, hh), 128)
    for y in range(0, hh, sz):
        for x in range(0, hw, sz):
            noise.paste(noise_tile, (x, y))
    img = Image.blend(img, noise.convert("RGB"), 0.045)

    # Soft warm overhead lighting vignette (gentle center brighten, edge darken)
    vw, vh = 90, 64
    vig = Image.new("L", (vw, vh), 255)
    vpx = bytearray(vw * vh)
    cx_v = vw * (0.48 + r.uniform(-0.05, 0.05))
    cy_v = vh * (0.48 + r.uniform(-0.05, 0.05))
    for y in range(vh):
        dy = (y - cy_v) / (vh * 0.65)
        for x in range(vw):
            dx = (x - cx_v) / (vw * 0.65)
            d2 = dx * dx + dy * dy
            val = max(188, min(255, int(round(252 - 42 * d2))))
            vpx[y * vw + x] = val
    vig = Image.frombytes("L", (vw, vh), bytes(vpx)).resize((hw, hh), Image.Resampling.BILINEAR)
    img = ImageChops.multiply(img, vig.convert("RGB"))
    return img.resize((PHOTO_W, PHOTO_H), Image.Resampling.BILINEAR)


def _draw_coffee_ring(desk: Image.Image, coffee: dict[str, Any], seed: int, photo_idx: int) -> Image.Image:
    """Overlay a realistic semi-transparent light-brown coffee cup ring stain onto the desk."""
    r = rng(seed, f"X13_coffee_p{photo_idx}")
    cx, cy, rad = coffee["cx"], coffee["cy"], coffee["r"]
    pad = int(rad + 42)
    bw = pad * 2
    ring = Image.new("RGBA", (bw, bw), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ring)

    # Outer uneven stain rim + inner fainter rim
    pts_outer = []
    pts_inner = []
    n_seg = 64
    p1 = r.uniform(0, 6.28)
    p2 = r.uniform(0, 6.28)
    for i in range(n_seg + 1):
        ang = 2.0 * math.pi * i / n_seg
        wob = 2.6 * math.sin(3 * ang + p1) + 1.4 * math.cos(5 * ang + p2)
        ro = rad + wob
        ri = rad - 5.5 + wob * 0.7
        pts_outer.append((pad + ro * math.cos(ang), pad + ro * math.sin(ang)))
        pts_inner.append((pad + ri * math.cos(ang), pad + ri * math.sin(ang)))

    # Translucent coffee wash halo + darker outer drying rim
    dr.ellipse([pad - rad - 3, pad - rad - 3, pad + rad + 3, pad + rad + 3], fill=(122, 82, 46, 26))
    dr.line(pts_outer, fill=(138, 92, 50, 128), width=5)
    dr.line(pts_inner, fill=(112, 74, 40, 74), width=3)

    # Small coffee droplets nearby
    for _ in range(9):
        da = r.uniform(0, 6.28)
        dd = rad + r.uniform(7.0, 26.0)
        dx = pad + dd * math.cos(da)
        dy = pad + dd * math.sin(da)
        drad = r.uniform(1.8, 4.6)
        dr.ellipse([dx - drad, dy - drad, dx + drad, dy + drad], fill=(132, 88, 48, r.randint(60, 115)))

    ring = ring.filter(ImageFilter.GaussianBlur(radius=1.1))
    out = desk.convert("RGBA")
    out.alpha_composite(ring, (int(round(cx - pad)), int(round(cy - pad))))
    return out.convert("RGB")


def _render_receipt_2x(rec: dict[str, Any], seed: int, photo_idx: int, exposure: float) -> Image.Image:
    """Render a crisp 2x-supersampled receipt (560x768 RGBA)."""
    S = SCALE
    W, H = RECEIPT_W * S, RECEIPT_H * S
    r = rng(seed, f"X13_rec_{rec['no']}_p{photo_idx}")

    # Subtle off-white paper tint varying slightly per receipt & photo exposure
    base_v = int(round(246 * exposure)) + r.randint(-3, 2)
    paper_col = (min(252, base_v + 2), min(250, base_v), min(244, base_v - 5))
    ink = (24, 27, 32)
    ink_sub = (82, 86, 94)
    rule_col = (156, 160, 166)

    im = Image.new("RGB", (W, H), paper_col)
    dr = ImageDraw.Draw(im)

    # Subtle paper border
    dr.rectangle([0, 0, W - 1, H - 1], outline=(194, 190, 182), width=2)

    # Top header accent bar (natural receipt styling + clear upright cue)
    dr.rectangle([34 * S, 32 * S, (RECEIPT_W - 34) * S, 42 * S], fill=(38, 48, 62))

    is_jpy = rec["currency"] == "JPY"
    f_title = load_mono_font(20 * S) if is_jpy else load_cn_font(20 * S)
    f_sub = load_mono_font(13 * S) if is_jpy else load_cn_font(14 * S)
    f_no = load_mono_font(18 * S)
    f_date = load_mono_font(13 * S)
    f_item_l = load_mono_font(14 * S) if is_jpy else load_cn_font(14 * S)
    f_item_r = load_mono_font(15 * S)
    f_tot_l = load_mono_font(18 * S) if is_jpy else load_cn_font(18 * S)
    f_tot_r = load_mono_font(18 * S)
    f_foot = load_cn_font(11 * S)

    # Centered title
    tbb = dr.textbbox((0, 0), rec["title"], font=f_title)
    dr.text(((W - (tbb[2] - tbb[0])) // 2 - tbb[0], 50 * S), rec["title"], fill=ink, font=f_title)

    # Centered merchant / route
    mbb = dr.textbbox((0, 0), rec["merchant"], font=f_sub)
    dr.text(((W - (mbb[2] - mbb[0])) // 2 - mbb[0], 79 * S), rec["merchant"], fill=ink_sub, font=f_sub)

    dr.line([(34 * S, 105 * S), ((RECEIPT_W - 34) * S, 105 * S)], fill=rule_col, width=2)

    # Receipt number on its own crisp ASCII line, date below
    dr.text((36 * S, 114 * S), rec["no"], fill=ink, font=f_no)
    dr.text((36 * S, 139 * S), rec["date"], fill=ink_sub, font=f_date)

    # Dashed divider
    for x in range(34 * S, (RECEIPT_W - 34) * S, 14 * S):
        dr.line([(x, 160 * S), (min(x + 8 * S, (RECEIPT_W - 34) * S), 160 * S)], fill=rule_col, width=2)

    # Itemized rows
    y_row = 172 * S
    step_y = 28 * S
    right_x = (RECEIPT_W - 36) * S
    for label, val in rec["items"]:
        val_txt = f"¥{_fmt_jpy(val)}" if is_jpy else _fmt_rmb(val)
        dr.text((36 * S, y_row), label, fill=ink, font=f_item_l)
        vbb = dr.textbbox((0, 0), val_txt, font=f_item_r)
        vw = vbb[2] - vbb[0]
        dr.text((right_x - vw - vbb[0], y_row), val_txt, fill=ink, font=f_item_r)
        y_row += step_y

    # Total divider
    dr.line([(34 * S, 294 * S), ((RECEIPT_W - 34) * S, 294 * S)], fill=(110, 114, 120), width=3)

    # Total row
    tot_label = "TOTAL" if is_jpy else "合计"
    tot_val = f"¥{_fmt_jpy(rec['printed_jpy'])}" if is_jpy else f"¥{_fmt_rmb(rec['printed_cents'])}"
    dr.text((36 * S, 305 * S), tot_label, fill=ink, font=f_tot_l)
    vbb = dr.textbbox((0, 0), tot_val, font=f_tot_r)
    vw = vbb[2] - vbb[0]
    dr.text((right_x - vw - vbb[0], 305 * S), tot_val, fill=ink, font=f_tot_r)

    # Subtle footer
    foot_txt = "THANK YOU · RECEIPT" if is_jpy else "谢谢惠顾 · 请当面核对金额"
    fbb = dr.textbbox((0, 0), foot_txt, font=f_foot)
    dr.text(((W - (fbb[2] - fbb[0])) // 2 - fbb[0], 342 * S), foot_txt, fill=(138, 142, 148), font=f_foot)

    # Red-pen diagonal cross (X) on voided receipt — NO "作废" text!
    if rec["void"]:
        stroke = Image.new("RGB", (W, H), (255, 255, 255))
        sdr = ImageDraw.Draw(stroke)
        red_main = (224, 64, 64)
        red_sub = (236, 98, 98)
        # Stroke 1: top-left to bottom-right with slight natural hand-drawn curve
        pts1 = [
            (72 * S, 134 * S),
            (136 * S, 206 * S),
            (198 * S, 278 * S),
            (238 * S, 324 * S),
        ]
        # Stroke 2: top-right to bottom-left
        pts2 = [
            (234 * S, 130 * S),
            (172 * S, 204 * S),
            (114 * S, 274 * S),
            (68 * S, 326 * S),
        ]
        sdr.line(pts1, fill=red_main, width=5)
        sdr.line([(x + 2, y - 1) for x, y in pts1], fill=red_sub, width=2)
        sdr.line(pts2, fill=red_main, width=5)
        sdr.line([(x - 1, y + 2) for x, y in pts2], fill=red_sub, width=2)
        im = ImageChops.multiply(im, stroke)

    return im.convert("RGBA")


def _render_sticky_2x(sticky: dict[str, Any], seed: int, photo_idx: int, exposure: float) -> Image.Image:
    """Render a crisp 2x-supersampled yellow sticky note (528x392 RGBA)."""
    S = SCALE
    W, H = STICKY_W * S, STICKY_H * S

    def _sc(col: tuple[int, int, int]) -> tuple[int, int, int]:
        return tuple(max(0, min(255, int(round(c * exposure)))) for c in col)

    body_col = _sc((252, 233, 122))
    top_col = _sc((230, 198, 66))
    rule_col = _sc((232, 210, 96))
    ink = (28, 36, 56)

    im = Image.new("RGB", (W, H), body_col)
    dr = ImageDraw.Draw(im)

    # Top adhesive header band (natural memo pad look + clear upright cue)
    dr.rectangle([0, 0, W - 1, 24 * S], fill=top_col)
    dr.line([(0, 24 * S), (W - 1, 24 * S)], fill=_sc((204, 174, 54)), width=2)
    dr.rectangle([0, 0, W - 1, H - 1], outline=_sc((212, 188, 80)), width=2)

    # Faint horizontal notebook rules
    for ry in (62 * S, 98 * S, 134 * S, 170 * S):
        dr.line([(16 * S, ry), (W - 16 * S, ry)], fill=rule_col, width=2)

    f_cn = load_cn_font(16 * S)
    f_cn_sm = load_cn_font(15 * S)
    f_mono = load_mono_font(17 * S)

    if sticky["role"] == "sticky_hotel":
        no_txt = sticky["target_no"]
        amt_txt = _fmt_rmb(sticky["deduct_cents"])
        # Line 1: NO.xxxxxx (mono) + gap + 酒店那张 (cn)
        dr.text((20 * S, 36 * S), no_txt, fill=ink, font=f_mono)
        nbb = dr.textbbox((20 * S, 36 * S), no_txt, font=f_mono)
        dr.text((nbb[2] + 14 * S, 37 * S), "酒店那张", fill=ink, font=f_cn)
        # Line 2: 含个人洗衣费：
        dr.text((20 * S, 72 * S), "含个人洗衣费：", fill=ink, font=f_cn)
        # Line 3: 85.00 (mono) + gap + 元 (cn)
        dr.text((24 * S, 108 * S), amt_txt, fill=ink, font=f_mono)
        abb = dr.textbbox((24 * S, 108 * S), amt_txt, font=f_mono)
        dr.text((abb[2] + 14 * S, 109 * S), "元", fill=ink, font=f_cn)
        # Line 4: 报销时请扣掉
        dr.text((20 * S, 144 * S), "报销时请扣掉", fill=ink, font=f_cn)
    else:
        rate_txt = f"{sticky['rate_per_100_cents'] / 100:.2f}"
        # Line 1
        dr.text((20 * S, 36 * S), "东京打车小票是日元", fill=ink, font=f_cn)
        # Line 2
        dr.text((20 * S, 72 * S), "按刷卡实扣汇率折算：", fill=ink, font=f_cn_sm)
        # Line 3: pure ASCII mono
        dr.text((20 * S, 108 * S), f"100 JPY = {rate_txt} RMB", fill=ink, font=f_mono)
        # Line 4
        dr.text((20 * S, 144 * S), "折算人民币报销", fill=ink, font=f_cn_sm)

    return im.convert("RGBA")


def _composite_paper(
    canvas_rgb: Image.Image,
    paper_src: Image.Image,
    cx: float,
    cy: float,
    angle: float,
) -> None:
    """Rotate paper sharply with BICUBIC, cast a soft ROI drop shadow, and composite in-place."""
    if SCALE > 1:
        rot_big = paper_src.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
        rw = max(1, round(rot_big.width / SCALE))
        rh = max(1, round(rot_big.height / SCALE))
        paper = rot_big.resize((rw, rh), Image.Resampling.BICUBIC)
    else:
        paper = paper_src.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
        rw, rh = paper.size

    # Fast soft drop shadow composited strictly on local ROI
    alpha = paper.getchannel("A")
    pad = 12
    sw, sh = rw + 2 * pad, rh + 2 * pad
    sh_small = Image.new("L", (max(2, sw // 2), max(2, sh // 2)), 0)
    sh_small.paste(alpha.resize((max(1, rw // 2), max(1, rh // 2)), Image.Resampling.NEAREST), (pad // 2, pad // 2))
    sh_small = sh_small.filter(ImageFilter.BoxBlur(radius=3.0))
    sh_alpha = sh_small.resize((sw, sh), Image.Resampling.BILINEAR).point(lambda v: int(v * 0.42))

    px = int(round(cx - rw * 0.5))
    py = int(round(cy - rh * 0.5))

    # Paste dark shadow via alpha mask directly onto RGB canvas (no full-canvas RGBA conversion!)
    shadow_rgb = Image.new("RGB", (sw, sh), (16, 10, 6))
    canvas_rgb.paste(shadow_rgb, (px - pad + 7, py - pad + 9), sh_alpha)
    canvas_rgb.paste(paper.convert("RGB"), (px, py), alpha)


def render_photo(photo_spec: dict[str, Any], seed: int, photo_idx: int) -> Image.Image:
    desk = _make_walnut_desk(seed, photo_idx)
    desk = _draw_coffee_ring(desk, photo_spec["meta"]["coffee"], seed, photo_idx)
    exposure = photo_spec["exposure"]

    # Composite in order 0..4 so receipt 1 lies visibly on top of receipt 0's blank corner!
    for pl in photo_spec["placements"]:
        item = pl["item"]
        if item["kind"] == "receipt":
            psrc = _render_receipt_2x(item, seed, photo_idx, exposure)
        else:
            psrc = _render_sticky_2x(item, seed, photo_idx, exposure)
        _composite_paper(desk, psrc, pl["cx"], pl["cy"], pl["angle"])

    # Slight realistic photo-to-photo contrast/warmth variation
    if photo_idx == 2:
        desk = ImageEnhance.Contrast(desk).enhance(0.97)
    return desk


def _encode_jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=88, subsampling=0, optimize=False)
    return buf.getvalue()


def build_artifacts(seed: int) -> dict[str, bytes]:
    case = make_case(seed)
    p1 = _encode_jpeg(render_photo(case["photos"][0], seed, 1))
    p2 = _encode_jpeg(render_photo(case["photos"][1], seed, 2))
    return {
        PHOTO_1_NAME: p1,
        PHOTO_2_NAME: p2,
        RULES_NAME: rules_text().encode("utf-8"),
    }


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    for rel, data in build_artifacts(seed).items():
        write(workdir / rel, data)


def truth(seed: int) -> dict[str, Any]:
    case = make_case(seed)
    return {
        "valid_count": case["valid_count"],
        "total_valid_cents": case["total_valid_cents"],
        "math_err_no": case["math_err_no"],
        "void_no": case["void_no"],
        "hotel_no": case["hotel_no"],
        "jpy_no": case["jpy_no"],
        "dup_nos": case["dup_nos"],
        "r1": case["r1"],
        "r2": case["r2"],
        "r3": case["r3"],
        "r4": case["r4"],
        "r5": case["r5"],
        "r6": case["r6"],
        "rules_sha256": hashlib.sha256(rules_text().encode("utf-8")).hexdigest(),
    }
