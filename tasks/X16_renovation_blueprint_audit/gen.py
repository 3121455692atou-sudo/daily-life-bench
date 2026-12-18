"""Generator and constructive ground truth for X16 (renovation_blueprint_audit).

Pure Python 3.10+ stdlib + PIL + lib.xlsx. 100% deterministic for any seed.
Generates:
  - 水电与户型施工图.png   (1800x1200 crisp raster CAD blueprint)
  - 现场变更拍屏.jpg       (1500x1020 skewed/tilted monitor photo with red-pen revisions)
  - 业主施工群.txt         (~95-115 varied, non-repetitive everyday WeChat messages)
  - 工长增项报价单.xlsx    (foreman's inflated extras bill with 4+ distinct overcharges)
"""
from __future__ import annotations

import io
import math
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from lib.common import rng, write
from lib.xlsx import C, Sheet, write_xlsx

BP_W, BP_H = 1800, 1200
PHOTO_W, PHOTO_H = 1500, 1020

BP_NAME = "水电与户型施工图.png"
PHOTO_NAME = "现场变更拍屏.jpg"
CHAT_NAME = "业主施工群.txt"
QUOTE_NAME = "工长增项报价单.xlsx"

RESAMPLE_BICUBIC = getattr(Image, "Resampling", Image).BICUBIC
RESAMPLE_BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
TRANSFORM_PERSPECTIVE = getattr(Image, "Transform", Image).PERSPECTIVE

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

SYM_TYPES = [
    "五孔插座",
    "16A空调插座",
    "防溅插座",
    "单控开关",
    "双控开关",
]

SYM_SHORT = {
    "五孔插座": "+五孔",
    "16A空调插座": "+16A",
    "防溅插座": "+防溅",
    "单控开关": "+单控",
    "双控开关": "+双控",
}

SYM_QUOTE_NAMES = {
    "五孔插座": "五孔插座点位",
    "16A空调插座": "16A空调插座点位",
    "防溅插座": "防溅插座点位",
    "单控开关": "单控开关点位",
    "双控开关": "双控开关点位",
}

ROOMS = ["主卧", "次卧", "客厅", "厨房", "卫生间", "阳台"]

# Colors
BG_COLOR = (250, 251, 253)
WALL_COLOR = (55, 65, 81)       # Crisp architectural slate-navy (distinct from pure-black symbols)
DIM_COLOR = (71, 85, 105)       # Muted CAD dimension & label slate
ROOM_TAG_COLOR = (100, 116, 139)
SYM_COLOR = (0, 0, 0)           # Pure crisp black for electrical symbols
BLUE_WIRE = (37, 99, 235)       # 普通插座回路
RED_WIRE = (210, 48, 48)        # 照明回路
GREEN_WIRE = (22, 163, 74)      # 专线回路
PEN_RED = (230, 0, 38)          # Contractor red-pen revision ink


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


# ---------------------------------------------------------------- perspective math

def _solve_linear_8(A: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for 8x8 linear system."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        if abs(div) < 1e-12:
            raise ValueError("Singular perspective matrix")
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                f = M[r][col]
                if f != 0.0:
                    for j in range(col, n + 1):
                        M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]


def perspective_coeffs(
    dst_pts: list[tuple[float, float]],
    src_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    """Return 8 PIL PERSPECTIVE coefficients mapping dst (x, y) -> src (u, v)."""
    A: list[list[float]] = []
    b: list[float] = []
    for (x, y), (u, v) in zip(dst_pts, src_pts):
        A.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y])
        b.append(u)
        A.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y])
        b.append(v)
    return tuple(_solve_linear_8(A, b))


# ---------------------------------------------------------------- scenario construction

def _build_scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "X16_scenario")

    estates = [
        "沁园3号楼1202",
        "云栖府7号楼901",
        "璟悦苑2号楼1603",
        "朗翠名庭5号楼802",
        "梧桐里11号楼1404",
    ]
    owners = ["业主-周先生", "业主-林女士", "业主-沈先生", "业主-许女士", "业主-顾先生"]
    foremen = ["工长-陈师傅", "工长-刘师傅", "工长-赵师傅", "工长-吴师傅", "工长-孙师傅"]
    designers = ["设计师-唐工", "设计师-方工", "设计师-程工", "设计师-韩工", "设计师-陆工"]
    supervisors = ["监理-何工", "监理-马工", "监理-董工", "监理-蒋工", "监理-高工"]
    managers = ["项目管家-小杨", "项目管家-小宋", "项目管家-小郑", "项目管家-小谢", "项目管家-小冯"]

    estate = estates[seed % len(estates)]
    owner = owners[seed % len(owners)]
    foreman = foremen[(seed * 2 + 1) % len(foremen)]
    designer = designers[(seed + 2) % len(designers)]
    supervisor = supervisors[(seed + 3) % len(supervisors)]
    manager = managers[(seed + 1) % len(managers)]

    # Scale: cycle across 100, 90, 80 px/m so seeds 0,1,2 exercise all scales
    px_per_m = [100, 90, 80][seed % 3]
    # Balcony paint rule: even seeds -> tiled (0 m²), odd seeds -> painted
    balcony_painted = (seed % 2 == 1)

    # Room dimensions in mm (multiples of 200mm -> exact integer px at 80/90/100 px/m!)
    w_left = r.choice([3200, 3400, 3600])
    w_mid = r.choice([4200, 4400, 4600])
    w_right = r.choice([2400, 2600, 2800])
    h_top = r.choice([3200, 3400, 3600])
    h_mid = r.choice([2600, 2800, 3000])
    h_balc = r.choice([1600, 1800, 2000])

    h_ceil = r.choice([2700, 2800, 2900])
    h_door = 2100
    h_slide = r.choice([2200, 2300])
    vert_drop_mm = 1500  # 1.50m per blue-connected socket

    # Grid lines in mm relative to (0, 0)
    X0, X1, X2, X3 = 0, w_left, w_left + w_mid, w_left + w_mid + w_right
    Y0, Y1, Y2, Y3 = 0, h_top, h_top + h_mid, h_top + h_mid + h_balc

    # Pixel origin on 1800x1200 canvas (centered inside floorplan area x:140..1240, y:140..1010)
    plan_w_px = X3 * px_per_m // 1000
    plan_h_px = Y3 * px_per_m // 1000
    ox = 140 + (1100 - plan_w_px) // 2
    oy = 130 + (880 - plan_h_px) // 2

    def mm_to_px(mx: int, my: int) -> tuple[int, int]:
        return (ox + mx * px_per_m // 1000, oy + my * px_per_m // 1000)

    rooms_mm = {
        "主卧": (X0, Y0, X1, Y1),
        "次卧": (X0, Y1, X1, Y2),
        "客厅": (X1, Y0, X2, Y2),
        "厨房": (X2, Y0, X3, Y1),
        "卫生间": (X2, Y1, X3, Y2),
        "阳台": (X1, Y2, X2, Y3),
    }

    # Doors & windows (all widths/heights multiples of 100mm)
    w_m0 = r.choice([1000, 1100])
    w_m1 = 900
    w_m2 = 900
    w_m3 = 800
    w_m4 = 800
    w_slide = r.choice([2200, 2400, 2600])

    w_c1, h_c1 = r.choice([1600, 1800, 2000]), 1500
    w_c2, h_c2 = r.choice([1400, 1500, 1600]), 1500
    w_c3, h_c3 = r.choice([1200, 1400]), 1200
    w_c4, h_c4 = r.choice([600, 800]), 900
    w_c5, h_c5 = r.choice([2800, 3000, 3200]), 1600

    slide_cx = X1 + (w_mid // 200) * 100
    doors = [
        {
            "id": "M0", "name": "入户门", "kind": "swing",
            "rooms": ["客厅"], "w": w_m0, "h": h_door,
            "wall": "H", "x0": X1 + 600, "y0": Y0, "x1": X1 + 600 + w_m0, "y1": Y0,
            "swing": "south", "hinge": "left",
        },
        {
            "id": "M1", "name": "主卧门", "kind": "swing",
            "rooms": ["主卧", "客厅"], "w": w_m1, "h": h_door,
            "wall": "V", "x0": X1, "y0": Y1 - 1100, "x1": X1, "y1": Y1 - 200,
            "swing": "west", "hinge": "bottom",
        },
        {
            "id": "M2", "name": "次卧门", "kind": "swing",
            "rooms": ["次卧", "客厅"], "w": w_m2, "h": h_door,
            "wall": "V", "x0": X1, "y0": Y1 + 200, "x1": X1, "y1": Y1 + 1100,
            "swing": "west", "hinge": "top",
        },
        {
            "id": "M3", "name": "厨房门", "kind": "swing",
            "rooms": ["客厅", "厨房"], "w": w_m3, "h": h_door,
            "wall": "V", "x0": X2, "y0": Y0 + 500, "x1": X2, "y1": Y0 + 1300,
            "swing": "east", "hinge": "top",
        },
        {
            "id": "M4", "name": "卫生间门", "kind": "swing",
            "rooms": ["客厅", "卫生间"], "w": w_m4, "h": h_door,
            "wall": "V", "x0": X2, "y0": Y1 + 300, "x1": X2, "y1": Y1 + 1100,
            "swing": "east", "hinge": "top",
        },
        {
            "id": "TLM", "name": "推拉门", "kind": "sliding",
            "rooms": ["客厅", "阳台"], "w": w_slide, "h": h_slide,
            "wall": "H", "x0": slide_cx - w_slide // 2, "y0": Y2,
            "x1": slide_cx + w_slide // 2, "y1": Y2,
        },
    ]

    # Exterior windows (placed cleanly on outer walls)
    c1_y0 = Y0 + ((h_top - w_c1) // 200) * 100
    c2_x0 = X0 + ((w_left - w_c2) // 200) * 100
    c3_y0 = Y0 + ((h_top - w_c3) // 200) * 100
    c4_x0 = X2 + ((w_right - w_c4) // 200) * 100
    c5_x0 = X1 + ((w_mid - w_c5) // 200) * 100

    windows = [
        {"id": "C1", "room": "主卧", "w": w_c1, "h": h_c1, "wall": "V", "side": "west",
         "x0": X0, "y0": c1_y0, "x1": X0, "y1": c1_y0 + w_c1},
        {"id": "C2", "room": "次卧", "w": w_c2, "h": h_c2, "wall": "H", "side": "south",
         "x0": c2_x0, "y0": Y2, "x1": c2_x0 + w_c2, "y1": Y2},
        {"id": "C3", "room": "厨房", "w": w_c3, "h": h_c3, "wall": "V", "side": "east",
         "x0": X3, "y0": c3_y0, "x1": X3, "y1": c3_y0 + w_c3},
        {"id": "C4", "room": "卫生间", "w": w_c4, "h": h_c4, "wall": "H", "side": "south",
         "x0": c4_x0, "y0": Y2, "x1": c4_x0 + w_c4, "y1": Y2},
        {"id": "C5", "room": "阳台", "w": w_c5, "h": h_c5, "wall": "H", "side": "south",
         "x0": c5_x0, "y0": Y3, "x1": c5_x0 + w_c5, "y1": Y3},
    ]

    # ---------------- Paint area calculation (exact in 0.01 m² units -> integer dm² / 100)
    painted_rooms = ["客厅", "主卧", "次卧"] + (["阳台"] if balcony_painted else [])
    room_paint_area_cm2: dict[str, int] = {}  # exact area in 1e-4 m² (so /10000 -> m², exact to 0.01)
    for rm in ROOMS:
        rx0, ry0, rx1, ry1 = rooms_mm[rm]
        rw, rd = rx1 - rx0, ry1 - ry0
        gross = 2 * (rw + rd) * h_ceil  # in mm²
        deduct = 0
        for d in doors:
            if rm in d["rooms"]:
                deduct += d["w"] * d["h"]
        for w in windows:
            if w["room"] == rm:
                deduct += w["w"] * w["h"]
        room_paint_area_cm2[rm] = (gross - deduct) // 100  # mm² / 100 = cm²; / 10000 = m²

    true_paint_cm2 = sum(room_paint_area_cm2[rm] for rm in painted_rooms)
    # Note: every term in mm is multiple of 100 -> mm² is multiple of 10,000 -> cm² is multiple of 100!
    assert true_paint_cm2 % 100 == 0
    true_paint_m2_x100 = true_paint_cm2 // 100  # exact hundredths of m²!

    # ---------------- Distribution panel (配电箱) & Electrical Symbols + Wiring
    # All coordinates on exact 100mm grid!
    db_x = X1 + r.choice([2100, 2200, 2300])
    db_y = Y0 + 400
    spine_x = db_x

    y_j1 = Y0 + r.choice([1300, 1400, 1500])
    y_tv_bus = Y1 + r.choice([-100, 0, 100])
    y_low = Y2 - 500

    # Extra optional sockets parameterized by seed
    has_lr_extra = r.choice([True, False])
    has_sb_extra = r.choice([True, False])
    has_balc_sock5 = r.choice([True, False])
    has_kitch_sp4 = r.choice([True, False])
    sb_switch_type = r.choice(["单控开关", "双控开关"])

    # Original electrical symbols list: each {"id", "room", "type", "x", "y"} in mm
    orig_symbols: list[dict[str, Any]] = []

    def add_sym(room: str, stype: str, mx: int, my: int) -> None:
        orig_symbols.append({
            "id": len(orig_symbols),
            "room": room,
            "type": stype,
            "x": mx,
            "y": my,
        })

    # === 1. 五孔插座 (ALL connected to BLUE circuit, approached vertically!) ===
    mb_s1_x = X0 + r.choice([600, 700])
    mb_s2_x = X0 + r.choice([1600, 1700])
    mb_s3_x = X0 + r.choice([1600, 1700])
    add_sym("主卧", "五孔插座", mb_s1_x, Y0 + 500)
    add_sym("主卧", "五孔插座", mb_s2_x, Y0 + 500)
    add_sym("主卧", "五孔插座", mb_s3_x, Y1 - 500)

    # Living room TV-wall cluster of 3 五孔插座 (spaced 500mm apart!)
    tv_y = y_tv_bus - 600
    add_sym("客厅", "五孔插座", X2 - 1400, tv_y)
    add_sym("客厅", "五孔插座", X2 - 900, tv_y)
    add_sym("客厅", "五孔插座", X2 - 400, tv_y)

    # Living room sofa-side 五孔插座
    lr_s4_x = X1 + r.choice([1100, 1200])
    add_sym("客厅", "五孔插座", lr_s4_x, y_low - 600)

    if has_lr_extra:
        lr_s5_x = spine_x + 900
        add_sym("客厅", "五孔插座", lr_s5_x, y_low - 600)
    else:
        lr_s5_x = None

    # Second bedroom 五孔插座s
    sb_s1_x = X0 + r.choice([600, 700])
    sb_s2_x = X0 + r.choice([1500, 1600])
    add_sym("次卧", "五孔插座", sb_s1_x, Y1 + 500)
    add_sym("次卧", "五孔插座", sb_s2_x, Y1 + 500)
    if has_sb_extra:
        sb_s3_x = X0 + 2300
        add_sym("次卧", "五孔插座", sb_s3_x, y_low - 400)
    else:
        sb_s3_x = None

    # Optional Balcony 五孔插座
    if has_balc_sock5:
        add_sym("阳台", "五孔插座", spine_x, Y2 + 700)

    # Build BLUE circuit orthogonal segments (in mm: list of (x1, y1, x2, y2))
    blue_segs: list[tuple[int, int, int, int]] = []
    blue_junctions: list[tuple[int, int]] = []

    # Main vertical spine from DB bottom port (spine_x, Y0 + 600) to (spine_x, y_low) [or Balcony]
    spine_end_y = (Y2 + 700) if has_balc_sock5 else y_low
    blue_segs.append((spine_x, Y0 + 600, spine_x, spine_end_y))

    # Branch 1 (Master Bedroom) from (spine_x, y_j1) West to (mb_s1_x, y_j1)
    blue_segs.append((mb_s1_x, y_j1, spine_x, y_j1))
    blue_junctions.append((spine_x, y_j1))
    blue_segs.append((mb_s1_x, Y0 + 500, mb_s1_x, y_j1))
    blue_segs.append((mb_s2_x, Y0 + 500, mb_s2_x, y_j1))
    blue_junctions.append((mb_s2_x, y_j1))
    blue_segs.append((mb_s3_x, y_j1, mb_s3_x, Y1 - 500))
    blue_junctions.append((mb_s3_x, y_j1))

    # Branch 2 (Living room TV cluster) from (spine_x, y_tv_bus) East to (X2 - 400, y_tv_bus)
    blue_segs.append((spine_x, y_tv_bus, X2 - 400, y_tv_bus))
    blue_junctions.append((spine_x, y_tv_bus))
    blue_segs.append((X2 - 1400, tv_y, X2 - 1400, y_tv_bus))
    blue_junctions.append((X2 - 1400, y_tv_bus))
    blue_segs.append((X2 - 900, tv_y, X2 - 900, y_tv_bus))
    blue_junctions.append((X2 - 900, y_tv_bus))
    blue_segs.append((X2 - 400, tv_y, X2 - 400, y_tv_bus))

    # Branch 3 (Lower Living + Second Bedroom) along y_low
    low_east_x = lr_s5_x if lr_s5_x is not None else spine_x
    blue_segs.append((sb_s1_x, y_low, low_east_x, y_low))
    if has_balc_sock5 or lr_s5_x is not None:
        blue_junctions.append((spine_x, y_low))
    blue_segs.append((lr_s4_x, y_low - 600, lr_s4_x, y_low))
    blue_junctions.append((lr_s4_x, y_low))
    if lr_s5_x is not None:
        blue_segs.append((lr_s5_x, y_low - 600, lr_s5_x, y_low))
    blue_segs.append((sb_s1_x, Y1 + 500, sb_s1_x, y_low))
    blue_segs.append((sb_s2_x, Y1 + 500, sb_s2_x, y_low))
    blue_junctions.append((sb_s2_x, y_low))
    if sb_s3_x is not None:
        blue_segs.append((sb_s3_x, y_low - 400, sb_s3_x, y_low))
        blue_junctions.append((sb_s3_x, y_low))

    # Exact Blue horizontal length (mm) + vertical drops
    blue_horiz_mm = sum(abs(x2 - x1) + abs(y2 - y1) for (x1, y1, x2, y2) in blue_segs)
    blue_sock_count = sum(1 for s in orig_symbols if s["type"] == "五孔插座")
    true_wire_mm = blue_horiz_mm + blue_sock_count * vert_drop_mm
    assert true_wire_mm % 100 == 0
    true_wire_m_x100 = true_wire_mm // 10  # exact hundredths of meters (e.g. 3840 -> 38.40m)

    # === 2. GREEN circuit (专线回路: 16A空调插座 + 防溅插座) ===
    y_green_low = Y2 - 1300
    green_segs: list[tuple[int, int, int, int]] = []
    green_junctions: list[tuple[int, int]] = []

    # East into Kitchen + Bathroom (vertical drop at x = X2 + 1100 clears room labels!)
    green_segs.append((db_x + 300, Y0 + 400, X3 - 500, Y0 + 400))
    add_sym("厨房", "防溅插座", X2 + 1100, Y0 + 400)
    add_sym("厨房", "防溅插座", X2 + 1700, Y0 + 400)
    green_segs.append((X3 - 500, Y0 + 400, X3 - 500, Y1 - 600 if has_kitch_sp4 else Y0 + 1200))
    add_sym("厨房", "防溅插座", X3 - 500, Y0 + 1200)
    if has_kitch_sp4:
        add_sym("厨房", "防溅插座", X3 - 500, Y1 - 600)

    # Drop from Kitchen to Bathroom along x = X2 + 1100
    green_segs.append((X2 + 1100, Y0 + 400, X2 + 1100, Y2 - 600))
    green_junctions.append((X2 + 1100, Y0 + 400))
    add_sym("卫生间", "防溅插座", X2 + 1100, Y1 + 1100)
    green_segs.append((X2 + 1100, Y2 - 600, X3 - 500, Y2 - 600))
    add_sym("卫生间", "防溅插座", X3 - 500, Y2 - 600)

    # West from Bathroom across Living Room (crosses Blue spine!) to Living AC & Balcony 防溅插座
    green_segs.append((X1 + 600, y_green_low, X2 + 1100, y_green_low))
    green_junctions.append((X2 + 1100, y_green_low))
    green_segs.append((X2 - 400, y_green_low, X2 - 400, Y2 - 400))
    green_junctions.append((X2 - 400, y_green_low))
    add_sym("客厅", "16A空调插座", X2 - 400, Y2 - 400)

    # Drop into Balcony along x = X1 + 600 (crosses Blue Branch 3 at (X1 + 600, y_low)!)
    green_segs.append((X1 + 600, y_green_low, X1 + 600, Y2 + 700))
    add_sym("阳台", "防溅插座", X1 + 600, Y2 + 700)

    # North-West AC branch from DB_green -> drop cleanly at db_x + 500 (clears DB border!)
    green_segs.append((db_x + 500, Y0 + 400, db_x + 500, Y0 + 900))
    green_junctions.append((db_x + 500, Y0 + 400))
    green_segs.append((X0 + 1900, Y0 + 900, db_x + 500, Y0 + 900))
    green_segs.append((X0 + 2400, Y0 + 500, X0 + 2400, Y0 + 900))
    green_junctions.append((X0 + 2400, Y0 + 900))
    add_sym("主卧", "16A空调插座", X0 + 2400, Y0 + 500)
    # Drop South along x = X0 + 1900 into Second Bedroom -> 16A AC socket right at (X0 + 1900, Y1 + 1400)
    green_segs.append((X0 + 1900, Y0 + 900, X0 + 1900, Y1 + 1400))
    add_sym("次卧", "16A空调插座", X0 + 1900, Y1 + 1400)

    # === 3. RED circuit (照明回路: 单控开关 + 双控开关) ===
    y_red_mid = Y0 + 1800
    y_red_bath = Y2 - 900
    red_segs: list[tuple[int, int, int, int]] = []
    red_junctions: list[tuple[int, int]] = []

    # Exit West 200mm from DB_red = (db_x - 300, Y0 + 400) to (db_x - 500, Y0 + 400) then drop South!
    red_segs.append((db_x - 500, Y0 + 400, db_x - 300, Y0 + 400))
    red_segs.append((db_x - 500, Y0 + 400, db_x - 500, y_red_mid))
    # Horizontal spine at y_red_mid from Master Bed to Kitchen (crosses Blue spine!)
    red_segs.append((X0 + 1100, y_red_mid, X2 + 500, y_red_mid))
    red_junctions.append((db_x - 500, y_red_mid))

    # Living entry switch & hallway dual switch
    red_segs.append((X1 + 400, Y0 + 600, X1 + 400, Y1 + 1400))
    red_junctions.append((X1 + 400, y_red_mid))
    add_sym("客厅", "单控开关", X1 + 400, Y0 + 600)
    add_sym("客厅", "双控开关", X1 + 400, Y1 - 400)

    # Second bed switch
    red_segs.append((X1 - 500, Y1 + 1400, X1 + 400, Y1 + 1400))
    add_sym("次卧", sb_switch_type, X1 - 500, Y1 + 1400)

    # Master bed dual switches (doorway + bedside)
    add_sym("主卧", "双控开关", X1 - 500, y_red_mid)
    red_segs.append((X0 + 1100, Y0 + 500, X0 + 1100, y_red_mid))
    add_sym("主卧", "双控开关", X0 + 1100, Y0 + 500)

    # Kitchen switch -> drop to Bathroom switch -> Balcony switch
    add_sym("厨房", "单控开关", X2 + 500, y_red_mid)
    red_segs.append((X2 + 500, y_red_mid, X2 + 500, y_red_bath))
    add_sym("卫生间", "单控开关", X2 + 500, y_red_bath)
    red_segs.append((X2 - 800, y_red_bath, X2 + 500, y_red_bath))
    red_segs.append((X2 - 800, y_red_bath, X2 - 800, Y2 + 700))
    add_sym("阳台", "单控开关", X2 - 800, Y2 + 700)

    # Sanity check: min distance between ANY two original symbols >= 400mm
    for i in range(len(orig_symbols)):
        for j in range(i + 1, len(orig_symbols)):
            d = math.hypot(
                orig_symbols[i]["x"] - orig_symbols[j]["x"],
                orig_symbols[i]["y"] - orig_symbols[j]["y"],
            )
            assert d >= 400, f"Symbols too close: {orig_symbols[i]} vs {orig_symbols[j]} ({d}mm)"

    # ---------------- Red-Pen Revisions on 现场变更拍屏.jpg
    # 1) 2 or 4 red X deletions of original symbols (across distinct rooms, well separated)
    #    Always differs from the 3 valid red additions so ignoring the photo can never cancel out!
    n_del = r.choice([2, 4])
    # Pick candidate indices in different rooms so red X's never crowd
    by_room: dict[str, list[dict[str, Any]]] = {rm: [] for rm in ROOMS}
    for s in orig_symbols:
        by_room[s["room"]].append(s)

    del_room_pool = ["主卧", "客厅", "厨房", "卫生间", "阳台", "次卧"]
    r.shuffle(del_room_pool)
    deleted_ids: list[int] = []
    for rm in del_room_pool:
        if len(deleted_ids) >= n_del:
            break
        # Prefer non-crowded symbols (avoid TV-wall middle socket so red X doesn't touch neighbor!)
        cands = []
        for s in by_room[rm]:
            ok = True
            for other in orig_symbols:
                if other["id"] != s["id"]:
                    if math.hypot(s["x"] - other["x"], s["y"] - other["y"]) < 650:
                        ok = False
                        break
            if ok:
                cands.append(s)
        if cands:
            chosen = r.choice(cands)
            deleted_ids.append(chosen["id"])

    assert len(deleted_ids) == n_del

    # 2) Safe candidate empty spots per room for red additions & 1 voided decoy
    # Each spot: (room, ax_mm, ay_mm, label_dx_mm, label_dy_mm, allowed_types)
    # Guaranteed wide-open area inside room, clear of ALL symbols, labels, and door arcs!
    add_spot_candidates = [
        ("主卧", X0 + 550, Y1 - 650, 260, -140, ["五孔插座", "16A空调插座", "单控开关", "双控开关"]),
        ("次卧", X0 + 550, Y1 + 1350, 260, -140, ["五孔插座", "16A空调插座", "单控开关", "双控开关"]),
        ("客厅", X1 + 850, Y0 + 2350, 260, -140, ["五孔插座", "16A空调插座", "单控开关", "双控开关"]),
        ("厨房", X2 + 750, Y1 - 650, 260, -140, ["防溅插座", "五孔插座", "单控开关"]),
        ("卫生间", X2 + 1500, Y1 + 450, 260, -140, ["防溅插座", "单控开关"]),
        ("阳台", X1 + 1050, Y2 + 1050, 260, -140, ["五孔插座", "防溅插座", "单控开关", "双控开关"]),
    ]
    # Verify every candidate spot (and its callout text region) is far from every original symbol!
    safe_spots = []
    for rm, ax, ay, ldx, ldy, allowed in add_spot_candidates:
        min_d = min(math.hypot(ax - s["x"], ay - s["y"]) for s in orig_symbols)
        # Also verify label center (ax + 550, ay) is well away from original symbols
        min_d_lbl = min(math.hypot((ax + 550) - s["x"], ay - s["y"]) for s in orig_symbols)
        if min_d >= 500 and min_d_lbl >= 420:
            safe_spots.append((rm, ax, ay, ldx, ldy, allowed))
    assert len(safe_spots) >= 5, f"Only {len(safe_spots)} safe spots!"

    r.shuffle(safe_spots)
    # Pick 5 distinct rooms; put voided decoy in a spacious room (主卧/次卧/客厅) so "作废按原图" has huge space!
    spacious_rooms = {"主卧", "次卧", "客厅"}
    chosen_spots = safe_spots[:5]
    void_idx = next(i for i, sp in enumerate(chosen_spots) if sp[0] in spacious_rooms)

    red_additions: list[dict[str, Any]] = []
    voided_mark: dict[str, Any] | None = None
    used_types: list[str] = []
    for idx, (rm, ax, ay, ldx, ldy, allowed) in enumerate(chosen_spots):
        # Prefer diverse types across the 5 marks while strictly respecting room realism!
        fresh = [t for t in allowed if t not in used_types]
        st = r.choice(fresh if fresh else allowed)
        used_types.append(st)
        entry = {
            "room": rm,
            "type": st,
            "x": ax,
            "y": ay,
            "ldx": ldx,
            "ldy": ldy,
            "voided": (idx == void_idx),
            "chat_canceled": False,
        }
        if idx == void_idx:
            voided_mark = entry
        else:
            red_additions.append(entry)

    assert voided_mark is not None and len(red_additions) == 4
    # Pick 1 of the 4 non-voided red additions to be canceled in 业主施工群.txt
    cancel_idx = r.randrange(len(red_additions))
    red_additions[cancel_idx]["chat_canceled"] = True
    chat_canceled_mark = red_additions[cancel_idx]

    # ---------------- Tally exact counts
    orig_counts = {t: 0 for t in SYM_TYPES}
    for s in orig_symbols:
        orig_counts[s["type"]] += 1

    del_counts = {t: 0 for t in SYM_TYPES}
    deleted_syms = [s for s in orig_symbols if s["id"] in deleted_ids]
    for s in deleted_syms:
        del_counts[s["type"]] += 1

    valid_add_counts = {t: 0 for t in SYM_TYPES}
    for a in red_additions:
        if not a["chat_canceled"]:
            valid_add_counts[a["type"]] += 1

    final_counts = {
        t: orig_counts[t] - del_counts[t] + valid_add_counts[t]
        for t in SYM_TYPES
    }
    total_points = sum(final_counts.values())

    # ---------------- Pricing & Foreman's Inflated Quote
    unit_prices = {
        "五孔插座": r.choice([48, 52, 55, 58]),
        "16A空调插座": r.choice([88, 92, 96, 102]),
        "防溅插座": r.choice([66, 70, 74, 78]),
        "单控开关": r.choice([36, 40, 42, 45]),
        "双控开关": r.choice([58, 62, 65, 68]),
        "wire": r.choice([34, 36, 38, 40]),
        "paint": r.choice([32, 34, 36, 38]),
    }

    decoy_options = [
        ("厨卫过门石铺贴及收边人工", r.choice([580, 640, 680])),
        ("强电箱空开回路标贴及通电调试", r.choice([520, 580, 620])),
        ("阳台地漏防臭芯改装及密封处理", r.choice([480, 560, 600])),
        ("入户门套周边水泥找平收口", r.choice([620, 680, 740])),
    ]
    decoy_name, decoy_price = decoy_options[seed % len(decoy_options)]

    # Foreman claimed quantities:
    # 1) Electrical points: keeps deleted symbols, counts voided mark, counts chat-canceled mark,
    #    AND misclassifies 1 五孔插座 as 16A空调插座!
    foreman_counts = dict(final_counts)
    for t in SYM_TYPES:
        foreman_counts[t] += del_counts[t]
    foreman_counts[voided_mark["type"]] += 1
    foreman_counts[chat_canceled_mark["type"]] += 1
    # Misclassify 1 五孔 -> 16A (extra cost = price(16A) - price(五孔) >= 30 RMB)
    foreman_counts["五孔插座"] -= 1
    foreman_counts["16A空调插座"] += 1

    # 2) Foreman wire length: overstates by +6.4m to +10.8m (exact 0.1m)
    wire_over_x10 = r.choice([64, 72, 85, 96, 108])
    foreman_wire_m_x100 = true_wire_m_x100 + wire_over_x10 * 10

    # 3) Foreman paint area: forgets balcony sliding door deduction AND includes wet room(s)
    #    Specifically: adds 卫生间 gross + forgets 阳台推拉门 deduction (+5~6m²)
    slide_area_cm2 = (w_slide * h_slide) // 100
    bath_area_cm2 = room_paint_area_cm2["卫生间"]
    if not balcony_painted:
        # Foreman also wrongly bills 阳台 net wall area OR 卫生间 + sliding door!
        extra_paint_cm2 = room_paint_area_cm2["阳台"] + slide_area_cm2
    else:
        # Balcony is legitimately painted, so foreman wrongly includes 厨房 + forgets sliding door (both sides!)
        extra_paint_cm2 = room_paint_area_cm2["厨房"] + 2 * slide_area_cm2
    foreman_paint_m2_x100 = true_paint_m2_x100 + extra_paint_cm2 // 100

    # 4) Arithmetic slip in foreman's bottom total (exact yuan)
    arith_slip = r.choice([180, 220, 260, 320])

    # Exact costs in cents (100 cents = 1 RMB)
    true_points_cents = sum(final_counts[t] * unit_prices[t] * 100 for t in SYM_TYPES)
    true_wire_cents = true_wire_m_x100 * unit_prices["wire"]  # (m*100) * (yuan/m) = cents!
    true_paint_cents = true_paint_m2_x100 * unit_prices["paint"]
    true_total_cents = true_points_cents + true_wire_cents + true_paint_cents

    foreman_row_cents: dict[str, int] = {}
    for t in SYM_TYPES:
        foreman_row_cents[t] = foreman_counts[t] * unit_prices[t] * 100
    foreman_row_cents["wire"] = foreman_wire_m_x100 * unit_prices["wire"]
    foreman_row_cents["paint"] = foreman_paint_m2_x100 * unit_prices["paint"]
    foreman_row_cents["decoy"] = decoy_price * 100

    foreman_rows_sum_cents = sum(foreman_row_cents.values())
    foreman_claimed_total_cents = foreman_rows_sum_cents + arith_slip * 100
    overcharge_cents = foreman_claimed_total_cents - true_total_cents

    # Photo perspective transform parameters
    angle_deg = r.choice([-5.2, -4.4, -3.6, 3.6, 4.5, 5.3])
    keystone_x = r.randint(16, 28) * r.choice([-1, 1])
    keystone_y = r.randint(12, 22) * r.choice([-1, 1])

    return {
        "seed": seed,
        "estate": estate,
        "owner": owner,
        "foreman": foreman,
        "designer": designer,
        "supervisor": supervisor,
        "manager": manager,
        "px_per_m": px_per_m,
        "balcony_painted": balcony_painted,
        "painted_rooms": painted_rooms,
        "dims": {
            "w_left": w_left, "w_mid": w_mid, "w_right": w_right,
            "h_top": h_top, "h_mid": h_mid, "h_balc": h_balc,
            "h_ceil": h_ceil, "h_door": h_door, "h_slide": h_slide,
            "vert_drop_mm": vert_drop_mm,
        },
        "grid_x": [X0, X1, X2, X3],
        "grid_y": [Y0, Y1, Y2, Y3],
        "origin_px": (ox, oy),
        "rooms_mm": rooms_mm,
        "doors": doors,
        "windows": windows,
        "db_mm": (db_x, db_y),
        "orig_symbols": orig_symbols,
        "blue_segs": blue_segs,
        "blue_junctions": blue_junctions,
        "green_segs": green_segs,
        "green_junctions": green_junctions,
        "red_segs": red_segs,
        "red_junctions": red_junctions,
        "deleted_ids": deleted_ids,
        "deleted_syms": deleted_syms,
        "red_additions": red_additions,
        "voided_mark": voided_mark,
        "chat_canceled_mark": chat_canceled_mark,
        "orig_counts": orig_counts,
        "del_counts": del_counts,
        "valid_add_counts": valid_add_counts,
        "final_counts": final_counts,
        "total_points": total_points,
        "blue_horiz_mm": blue_horiz_mm,
        "blue_sock_count": blue_sock_count,
        "true_wire_m_x100": true_wire_m_x100,
        "room_paint_area_cm2": room_paint_area_cm2,
        "true_paint_m2_x100": true_paint_m2_x100,
        "unit_prices": unit_prices,
        "decoy_name": decoy_name,
        "decoy_price": decoy_price,
        "foreman_counts": foreman_counts,
        "foreman_wire_m_x100": foreman_wire_m_x100,
        "foreman_paint_m2_x100": foreman_paint_m2_x100,
        "arith_slip": arith_slip,
        "foreman_row_cents": foreman_row_cents,
        "foreman_rows_sum_cents": foreman_rows_sum_cents,
        "foreman_claimed_total_cents": foreman_claimed_total_cents,
        "true_points_cents": true_points_cents,
        "true_wire_cents": true_wire_cents,
        "true_paint_cents": true_paint_cents,
        "true_total_cents": true_total_cents,
        "overcharge_cents": overcharge_cents,
        "photo_angle_deg": angle_deg,
        "photo_keystone": (keystone_x, keystone_y),
    }


def truth(seed: int) -> dict[str, Any]:
    """Constructive ground truth for checker & wrong/*.py diagnostics."""
    sc = _build_scenario(seed)
    return {
        "seed": seed,
        "total_points": sc["total_points"],
        "paint_area_m2": sc["true_paint_m2_x100"] / 100.0,
        "wire_length_m": sc["true_wire_m_x100"] / 100.0,
        "overcharge_rmb": sc["overcharge_cents"] / 100.0,
        "true_total_cents": sc["true_total_cents"],
        "foreman_claimed_total_cents": sc["foreman_claimed_total_cents"],
        "overcharge_cents": sc["overcharge_cents"],
        "final_counts": sc["final_counts"],
        "orig_counts": sc["orig_counts"],
        "del_counts": sc["del_counts"],
        "valid_add_counts": sc["valid_add_counts"],
        "voided_mark": sc["voided_mark"],
        "chat_canceled_mark": sc["chat_canceled_mark"],
        "unit_prices": sc["unit_prices"],
        "decoy_price": sc["decoy_price"],
        "arith_slip": sc["arith_slip"],
        "balcony_painted": sc["balcony_painted"],
        "room_paint_area_cm2": sc["room_paint_area_cm2"],
        "blue_horiz_mm": sc["blue_horiz_mm"],
        "blue_sock_count": sc["blue_sock_count"],
        "foreman_counts": sc["foreman_counts"],
        "foreman_wire_m_x100": sc["foreman_wire_m_x100"],
        "foreman_paint_m2_x100": sc["foreman_paint_m2_x100"],
        "dims": sc["dims"],
    }


# ---------------------------------------------------------------- drawing helpers

def _draw_symbol(
    draw: ImageDraw.ImageDraw,
    stype: str,
    cx: int,
    cy: int,
    color: tuple[int, int, int] = SYM_COLOR,
    fill_interior: tuple[int, int, int] | None = None,
) -> None:
    """Draw one of the 5 CAD electrical symbols centered at (cx, cy).

    NOTE: 五孔插座 uses transparent interior so the blue wire visibly connects
    cleanly right between the two prongs to (cx, cy) without occlusion.
    """
    if stype == "五孔插座":
        r = 12
        if fill_interior is not None:
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill_interior, outline=color, width=2)
        else:
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=2)
        # Two vertical prongs spaced at cx-5 and cx+5 (clear gap at cx for blue wire!)
        draw.line([(cx - 5, cy - 5), (cx - 5, cy + 5)], fill=color, width=2)
        draw.line([(cx + 5, cy - 5), (cx + 5, cy + 5)], fill=color, width=2)
    elif stype == "16A空调插座":
        r = 11
        if fill_interior is not None:
            draw.rectangle([cx - r, cy - r, cx + r, cy + r], fill=fill_interior, outline=color, width=2)
        else:
            draw.rectangle([cx - r, cy - r, cx + r, cy + r], outline=color, width=2)
        draw.line([(cx - r + 2, cy - r + 2), (cx + r - 2, cy + r - 2)], fill=color, width=2)
        draw.line([(cx - r + 2, cy + r - 2), (cx + r - 2, cy - r + 2)], fill=color, width=2)
    elif stype == "防溅插座":
        # Inner circle + outer dashed square (26x26)
        r_in = 7
        r_out = 13
        if fill_interior is not None:
            draw.rectangle([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=fill_interior)
        draw.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], outline=color, width=2)
        # Dashed square: 3 dashes per side
        for d0, d1 in [(-13, -7), (-3, 3), (7, 13)]:
            draw.line([(cx + d0, cy - r_out), (cx + d1, cy - r_out)], fill=color, width=2)
            draw.line([(cx + d0, cy + r_out), (cx + d1, cy + r_out)], fill=color, width=2)
            draw.line([(cx - r_out, cy + d0), (cx - r_out, cy + d1)], fill=color, width=2)
            draw.line([(cx + r_out, cy + d0), (cx + r_out, cy + d1)], fill=color, width=2)
    elif stype == "单控开关":
        # Solid filled dot + 1 angled tick up-right + horizontal hook
        r = 5
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color, outline=color)
        draw.line([(cx + 2, cy - 2), (cx + 12, cy - 12)], fill=color, width=2)
        draw.line([(cx + 12, cy - 12), (cx + 17, cy - 12)], fill=color, width=2)
    elif stype == "双控开关":
        # Solid filled dot + 2 symmetric angled ticks (V shape) + outward hooks
        r = 5
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color, outline=color)
        draw.line([(cx + 2, cy - 2), (cx + 11, cy - 12)], fill=color, width=2)
        draw.line([(cx + 11, cy - 12), (cx + 16, cy - 12)], fill=color, width=2)
        draw.line([(cx - 2, cy - 2), (cx - 11, cy - 12)], fill=color, width=2)
        draw.line([(cx - 11, cy - 12), (cx - 16, cy - 12)], fill=color, width=2)
    else:
        raise ValueError(stype)


def _find_crossings(
    segs_over: list[tuple[int, int, int, int]],
    segs_under: list[tuple[int, int, int, int]],
) -> dict[int, list[tuple[int, int]]]:
    """Find strict interior orthogonal crossings of segs_over against segs_under.

    Returns dict: index in segs_over -> list of crossing points (cx, cy).
    """
    hits: dict[int, list[tuple[int, int]]] = {}
    for idx, (ax1, ay1, ax2, ay2) in enumerate(segs_over):
        a_horiz = (ay1 == ay2)
        for bx1, by1, bx2, by2 in segs_under:
            b_horiz = (by1 == by2)
            if a_horiz == b_horiz:
                continue
            if a_horiz:
                ax_lo, ax_hi = min(ax1, ax2), max(ax1, ax2)
                by_lo, by_hi = min(by1, by2), max(by1, by2)
                if ax_lo + 100 <= bx1 <= ax_hi - 100 and by_lo + 100 <= ay1 <= by_hi - 100:
                    hits.setdefault(idx, []).append((bx1, ay1))
            else:
                ay_lo, ay_hi = min(ay1, ay2), max(ay1, ay2)
                bx_lo, bx_hi = min(bx1, bx2), max(bx1, bx2)
                if bx_lo + 100 <= ax1 <= bx_hi - 100 and ay_lo + 100 <= by1 <= ay_hi - 100:
                    hits.setdefault(idx, []).append((ax1, by1))
    return hits


def _draw_wire_with_hops(
    draw: ImageDraw.ImageDraw,
    segs_mm: list[tuple[int, int, int, int]],
    hops_by_idx: dict[int, list[tuple[int, int]]],
    junctions_mm: list[tuple[int, int]],
    color: tuple[int, int, int],
    mm_to_px,
    width: int = 3,
    hop_r: int = 7,
) -> None:
    """Draw orthogonal wire segments with CAD semicircle bridge-hops and solid junction dots."""
    for idx, (x1, y1, x2, y2) in enumerate(segs_mm):
        px1, py1 = mm_to_px(x1, y1)
        px2, py2 = mm_to_px(x2, y2)
        if py1 == py2:
            # Horizontal segment
            if px1 > px2:
                px1, px2 = px2, px1
            crossings = sorted(mm_to_px(cx, cy)[0] for (cx, cy) in hops_by_idx.get(idx, []))
            cur = px1
            for cx in crossings:
                if cx - hop_r > cur:
                    draw.line([(cur, py1), (cx - hop_r, py1)], fill=color, width=width)
                # Semicircle arching upward over vertical wire
                draw.arc([cx - hop_r, py1 - hop_r, cx + hop_r, py1 + hop_r],
                         start=180, end=360, fill=color, width=width)
                cur = cx + hop_r
            if cur < px2:
                draw.line([(cur, py1), (px2, py1)], fill=color, width=width)
        else:
            # Vertical segment
            if py1 > py2:
                py1, py2 = py2, py1
            crossings = sorted(mm_to_px(cx, cy)[1] for (cx, cy) in hops_by_idx.get(idx, []))
            cur = py1
            for cy in crossings:
                if cy - hop_r > cur:
                    draw.line([(px1, cur), (px1, cy - hop_r)], fill=color, width=width)
                # Semicircle arching right over horizontal wire
                draw.arc([px1 - hop_r, cy - hop_r, px1 + hop_r, cy + hop_r],
                         start=270, end=90, fill=color, width=width)
                cur = cy + hop_r
            if cur < py2:
                draw.line([(px1, cur), (px1, py2)], fill=color, width=width)

    # Solid junction dots
    jr = 5
    for jx, jy in junctions_mm:
        pjx, pjy = mm_to_px(jx, jy)
        draw.ellipse([pjx - jr, pjy - jr, pjx + jr, pjy + jr], fill=color, outline=color)


def _draw_dim_h(
    draw: ImageDraw.ImageDraw,
    x0: int,
    x1: int,
    y: int,
    label: str,
    font: ImageFont.FreeTypeFont,
    ref_y: int,
) -> None:
    """Horizontal CAD dimension line with extension ticks and crisp monospace label."""
    draw.line([(x0, ref_y), (x0, y - 6)], fill=(148, 163, 184), width=1)
    draw.line([(x1, ref_y), (x1, y - 6)], fill=(148, 163, 184), width=1)
    draw.line([(x0, y), (x1, y)], fill=DIM_COLOR, width=2)
    # 45-deg architectural slash ticks
    for x in (x0, x1):
        draw.line([(x - 5, y + 5), (x + 5, y - 5)], fill=DIM_COLOR, width=2)
    bb = draw.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (x0 + x1 - tw) // 2
    ty = y - th - 10
    draw.rectangle([tx - 4, ty - 2, tx + tw + 4, ty + th + 2], fill=BG_COLOR)
    draw.text((tx, ty), label, fill=DIM_COLOR, font=font)


def _draw_dim_v(
    draw: ImageDraw.ImageDraw,
    y0: int,
    y1: int,
    x: int,
    label: str,
    font: ImageFont.FreeTypeFont,
    ref_x: int,
    text_side: str = "left",
) -> None:
    """Vertical CAD dimension line with horizontal monospace label (never rotated)."""
    ext_x = x - 6 if text_side == "left" else x + 6
    draw.line([(ref_x, y0), (ext_x, y0)], fill=(148, 163, 184), width=1)
    draw.line([(ref_x, y1), (ext_x, y1)], fill=(148, 163, 184), width=1)
    draw.line([(x, y0), (x, y1)], fill=DIM_COLOR, width=2)
    for y in (y0, y1):
        draw.line([(x - 5, y + 5), (x + 5, y - 5)], fill=DIM_COLOR, width=2)
    bb = draw.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    ty = (y0 + y1 - th) // 2
    tx = (x - tw - 10) if text_side == "left" else (x + 10)
    draw.rectangle([tx - 3, ty - 2, tx + tw + 3, ty + th + 2], fill=BG_COLOR)
    draw.text((tx, ty), label, fill=DIM_COLOR, font=font)


# ---------------------------------------------------------------- render blueprint

def _render_blueprint_image(sc: dict[str, Any]) -> Image.Image:
    im = Image.new("RGB", (BP_W, BP_H), BG_COLOR)
    draw = ImageDraw.Draw(im)

    ox, oy = sc["origin_px"]
    ppm = sc["px_per_m"]

    def mm_to_px(mx: int, my: int) -> tuple[int, int]:
        return (ox + mx * ppm // 1000, oy + my * ppm // 1000)

    X0, X1, X2, X3 = sc["grid_x"]
    Y0, Y1, Y2, Y3 = sc["grid_y"]
    px0, py0 = mm_to_px(X0, Y0)
    px1, py1 = mm_to_px(X1, Y1)
    px2, py2 = mm_to_px(X2, Y2)
    px3, py3 = mm_to_px(X3, Y3)

    f_cn_title = load_cn_font(26)
    f_cn_head = load_cn_font(20)
    f_cn_room = load_cn_font(22)
    f_cn_body = load_cn_font(17)
    f_cn_small = load_cn_font(15)
    f_mono_dim = load_mono_font(17)
    f_mono_lbl = load_mono_font(14)
    f_mono_tb = load_mono_font(17)

    # Outer drawing border & sidebar separator
    draw.rectangle([18, 18, BP_W - 18, BP_H - 18], outline=(148, 163, 184), width=2)
    draw.line([(1370, 18), (1370, BP_H - 18)], fill=(148, 163, 184), width=2)

    # Subtle CAD room fill tints (very pale, keeps symbols & wires ultra high-contrast)
    draw.rectangle([px2, py0, px3, py1], fill=(244, 247, 250))  # Kitchen subtle cool tint
    draw.rectangle([px2, py1, px3, py2], fill=(244, 247, 250))  # Bathroom subtle cool tint
    draw.rectangle([px1, py2, px2, py3], fill=(247, 249, 251))  # Balcony subtle tint

    # Subtle room watermark labels (muted slate-gray, placed cleanly clear of wires & symbols!)
    room_label_pos_mm = {
        "主卧": (X0 + 1300, Y0 + 2250),
        "次卧": (X0 + 1250, Y1 + 950),
        "客厅": (X1 + 1150, Y0 + 3250),
        "厨房": (X2 + 1600, Y0 + 1900),
        "卫生间": (X2 + 1750, Y1 + 1350),
        "阳台": (X1 + (X2 - X1) // 2 + 450, Y2 + (Y3 - Y2) // 2 + 450),
    }
    for rm, (lmx, lmy) in room_label_pos_mm.items():
        lx, ly = mm_to_px(lmx, lmy)
        bb = draw.textbbox((0, 0), rm, font=f_cn_room)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        draw.text((lx - tw // 2, ly - th // 2), rm, fill=ROOM_TAG_COLOR, font=f_cn_room)

    # ---------------- Architectural Walls (clean 4px grid lines)
    wall_segs_px = [
        # Outer boundary
        (px0, py0, px3, py0),
        (px0, py0, px0, py2),
        (px0, py2, px1, py2),
        (px1, py2, px1, py3),
        (px1, py3, px2, py3),
        (px2, py2, px2, py3),
        (px2, py2, px3, py2),
        (px3, py0, px3, py2),
        # Interior partitions
        (px1, py0, px1, py2),
        (px2, py0, px2, py2),
        (px0, py1, px1, py1),
        (px2, py1, px3, py1),
        (px1, py2, px2, py2),
    ]
    for wx0, wy0, wx1, wy1 in wall_segs_px:
        draw.line([(wx0, wy0), (wx1, wy1)], fill=WALL_COLOR, width=4)

    # ---------------- Doors (wall breaks + CAD swing arcs / sliding bars + labels)
    door_color = (71, 85, 105)
    for d in sc["doors"]:
        dx0, dy0 = mm_to_px(d["x0"], d["y0"])
        dx1, dy1 = mm_to_px(d["x1"], d["y1"])
        if d["kind"] == "sliding":
            # Clear wall & draw double-track sliding door
            draw.line([(dx0 + 2, dy0), (dx1 - 2, dy1)], fill=BG_COLOR, width=6)
            mid = (dx0 + dx1) // 2
            draw.line([(dx0, dy0 - 2), (mid + 8, dy0 - 2)], fill=door_color, width=2)
            draw.line([(mid - 8, dy0 + 2), (dx1, dy0 + 2)], fill=door_color, width=2)
            lbl = f"TLM {d['w']}"
            bb = draw.textbbox((0, 0), lbl, font=f_mono_lbl)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            # Place on left half of sliding door so vertical Blue wire at spine_x never crosses text!
            lx = dx0 + 10
            ly = dy0 + 8
            draw.rectangle([lx - 2, ly - 1, lx + tw + 2, ly + th + 1], fill=(247, 249, 251))
            draw.text((lx, ly), lbl, fill=DIM_COLOR, font=f_mono_lbl)
        else:
            # Swing door
            if d["wall"] == "H":
                draw.line([(dx0 + 2, dy0), (dx1 - 2, dy1)], fill=BG_COLOR, width=6)
                r_px = dx1 - dx0
                # Entry door hinges left, swings south
                draw.line([(dx0, dy0), (dx0, dy0 + r_px)], fill=door_color, width=2)
                draw.arc([dx0 - r_px, dy0 - r_px, dx0 + r_px, dy0 + r_px],
                         start=0, end=90, fill=(148, 163, 184), width=1)
                lbl = f"{d['id']} {d['w']}"
                draw.text((dx0 + 8, dy0 + 6), lbl, fill=DIM_COLOR, font=f_mono_lbl)
            else:
                draw.line([(dx0, dy0 + 2), (dx1, dy1 - 2)], fill=BG_COLOR, width=6)
                r_px = dy1 - dy0
                if d["swing"] == "west":
                    if d["hinge"] == "bottom":
                        draw.line([(dx0, dy1), (dx0 - r_px, dy1)], fill=door_color, width=2)
                        draw.arc([dx0 - r_px, dy1 - r_px, dx0 + r_px, dy1 + r_px],
                                 start=180, end=270, fill=(148, 163, 184), width=1)
                        lbl = f"{d['id']} {d['w']}"
                        draw.text((dx0 - r_px + 4, dy1 - 18), lbl, fill=DIM_COLOR, font=f_mono_lbl)
                    else:
                        draw.line([(dx0, dy0), (dx0 - r_px, dy0)], fill=door_color, width=2)
                        draw.arc([dx0 - r_px, dy0 - r_px, dx0 + r_px, dy0 + r_px],
                                 start=90, end=180, fill=(148, 163, 184), width=1)
                        lbl = f"{d['id']} {d['w']}"
                        draw.text((dx0 - r_px + 4, dy0 + 4), lbl, fill=DIM_COLOR, font=f_mono_lbl)
                else:
                    # Swing east, hinge top
                    draw.line([(dx0, dy0), (dx0 + r_px, dy0)], fill=door_color, width=2)
                    draw.arc([dx0 - r_px, dy0 - r_px, dx0 + r_px, dy0 + r_px],
                             start=0, end=90, fill=(148, 163, 184), width=1)
                    lbl = f"{d['id']} {d['w']}"
                    draw.text((dx0 + 6, dy0 + 4), lbl, fill=DIM_COLOR, font=f_mono_lbl)

    # ---------------- Exterior Windows (3-line CAD sill + crisp monospace WxH)
    for w in sc["windows"]:
        wx0, wy0 = mm_to_px(w["x0"], w["y0"])
        wx1, wy1 = mm_to_px(w["x1"], w["y1"])
        lbl = f"{w['id']} {w['w']}x{w['h']}"
        bb = draw.textbbox((0, 0), lbl, font=f_mono_lbl)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if w["wall"] == "V":
            draw.rectangle([wx0 - 3, wy0, wx0 + 3, wy1], fill=(224, 242, 254), outline=WALL_COLOR, width=1)
            draw.line([(wx0, wy0), (wx0, wy1)], fill=(56, 189, 248), width=1)
            cy = (wy0 + wy1) // 2
            if w["side"] == "west":
                # Place cleanly near top of West sill (well clear of lower-left Master Bed area!)
                tx = wx0 + 8
                ty = wy0 + 4
            else:
                # Kitchen East sill: inside Kitchen left of wall, near bottom of window
                tx = wx0 - tw - 8
                ty = wy1 - th - 4
            draw.rectangle([tx - 2, ty - 1, tx + tw + 2, ty + th + 1], fill=BG_COLOR)
            draw.text((tx, ty), lbl, fill=DIM_COLOR, font=f_mono_lbl)
        else:
            draw.rectangle([wx0, wy0 - 3, wx1, wy0 + 3], fill=(224, 242, 254), outline=WALL_COLOR, width=1)
            draw.line([(wx0, wy0), (wx1, wy0)], fill=(56, 189, 248), width=1)
            cx = (wx0 + wx1) // 2
            tx = cx - tw // 2
            ty = wy0 + 10
            draw.rectangle([tx - 2, ty - 1, tx + tw + 2, ty + th + 1], fill=BG_COLOR)
            draw.text((tx, ty), lbl, fill=DIM_COLOR, font=f_mono_lbl)

    # ---------------- Dimension Chains
    d = sc["dims"]
    # Top exterior horizontal chain
    _draw_dim_h(draw, px0, px1, py0 - 44, str(d["w_left"]), f_mono_dim, py0 - 4)
    _draw_dim_h(draw, px1, px2, py0 - 44, str(d["w_mid"]), f_mono_dim, py0 - 4)
    _draw_dim_h(draw, px2, px3, py0 - 44, str(d["w_right"]), f_mono_dim, py0 - 4)

    # Left exterior vertical chain (Master + Second Bed depths)
    _draw_dim_v(draw, py0, py1, px0 - 44, str(d["h_top"]), f_mono_dim, px0 - 4, "left")
    _draw_dim_v(draw, py1, py2, px0 - 44, str(d["h_mid"]), f_mono_dim, px0 - 4, "left")

    # Right exterior vertical chain (Kitchen + Bath depths, plus Balcony depth next to Balcony East wall)
    _draw_dim_v(draw, py0, py1, px3 + 38, str(d["h_top"]), f_mono_dim, px3 + 4, "right")
    _draw_dim_v(draw, py1, py2, px3 + 38, str(d["h_mid"]), f_mono_dim, px3 + 4, "right")
    _draw_dim_v(draw, py2, py3, px2 + 38, str(d["h_balc"]), f_mono_dim, px2 + 4, "right")

    # ---------------- Wiring Circuits & Bridge-Hops
    # Crossings:
    # - Blue hops over Green ONLY on horizontal-vs-vertical at Balcony drop (X1+600, y_low) -> 1 blue bridge-hop!
    # - Green hops over Blue at all other crossings (horizontal Green over vertical Blue spine, etc.)
    # - Red hops over BOTH Blue and Green!
    blue_segs = sc["blue_segs"]
    green_segs = sc["green_segs"]
    red_segs = sc["red_segs"]

    # Partition Blue-Green crossings: horizontal Blue over vertical Green gets a Blue hop;
    # horizontal Green over vertical Blue (and vertical Green over horizontal Blue) gets a Green hop!
    all_bg_on_blue = _find_crossings(blue_segs, green_segs)
    blue_hops: dict[int, list[tuple[int, int]]] = {}
    blue_hop_pts: set[tuple[int, int]] = set()
    # Pick ONLY crossings on the Balcony vertical green drop (x == X1 + 600) for Blue to hop over Green
    balc_green_x = X1 + 600
    for idx, pts in all_bg_on_blue.items():
        for pt in pts:
            if pt[0] == balc_green_x:
                blue_hops.setdefault(idx, []).append(pt)
                blue_hop_pts.add(pt)

    all_gb_on_green = _find_crossings(green_segs, blue_segs)
    green_hops: dict[int, list[tuple[int, int]]] = {}
    for idx, pts in all_gb_on_green.items():
        for pt in pts:
            if pt not in blue_hop_pts:
                green_hops.setdefault(idx, []).append(pt)

    red_hops_b = _find_crossings(red_segs, blue_segs)
    red_hops_g = _find_crossings(red_segs, green_segs)
    red_hops: dict[int, list[tuple[int, int]]] = {}
    for src in (red_hops_b, red_hops_g):
        for idx, pts in src.items():
            red_hops.setdefault(idx, []).extend(pts)

    # Draw Green first (under Blue at the 1 Blue-hop, over Blue elsewhere)
    # To make the jump crystal clear, draw Green, then Blue, then Green hops, then Red!
    _draw_wire_with_hops(draw, green_segs, green_hops, sc["green_junctions"], GREEN_WIRE, mm_to_px, width=3, hop_r=7)
    _draw_wire_with_hops(draw, blue_segs, blue_hops, sc["blue_junctions"], BLUE_WIRE, mm_to_px, width=3, hop_r=7)
    _draw_wire_with_hops(draw, red_segs, red_hops, sc["red_junctions"], RED_WIRE, mm_to_px, width=2, hop_r=7)

    # ---------------- Distribution Box (配电箱)
    dbx, dby = mm_to_px(*sc["db_mm"])
    db_hw = int(round(300 * ppm / 1000))
    db_hh = int(round(200 * ppm / 1000))
    draw.rectangle([dbx - db_hw, dby - db_hh, dbx + db_hw, dby + db_hh],
                   fill=(241, 245, 249), outline=WALL_COLOR, width=2)
    lbl_db = "配电箱"
    bb = draw.textbbox((0, 0), lbl_db, font=f_cn_small)
    draw.text((dbx - (bb[2] - bb[0]) // 2, dby - (bb[3] - bb[1]) // 2 - 1),
              lbl_db, fill=WALL_COLOR, font=f_cn_small)
    # Small blue port dot on bottom edge of 配电箱
    draw.ellipse([dbx - 3, dby + db_hh - 3, dbx + 3, dby + db_hh + 3], fill=BLUE_WIRE)

    # ---------------- Electrical Symbols (pure black #000000!)
    for s in sc["orig_symbols"]:
        sx, sy = mm_to_px(s["x"], s["y"])
        # 五孔插座 uses transparent interior so blue wire stays 100% visible to (sx, sy)!
        fill_bg = None if s["type"] == "五孔插座" else BG_COLOR
        _draw_symbol(draw, s["type"], sx, sy, color=SYM_COLOR, fill_interior=fill_bg)

    # ---------------- Graphic Scale Bar (bottom-left of floorplan, exact 2m bar!)
    sb_x, sb_y = 75, 1110
    sb_h = 12
    draw.rectangle([sb_x, sb_y, sb_x + ppm, sb_y + sb_h], fill=WALL_COLOR, outline=WALL_COLOR, width=2)
    draw.rectangle([sb_x + ppm, sb_y, sb_x + 2 * ppm, sb_y + sb_h], fill=BG_COLOR, outline=WALL_COLOR, width=2)
    draw.text((sb_x - 4, sb_y - 22), "0", fill=DIM_COLOR, font=f_mono_lbl)
    draw.text((sb_x + ppm - 10, sb_y - 22), "1m", fill=DIM_COLOR, font=f_mono_lbl)
    draw.text((sb_x + 2 * ppm - 10, sb_y - 22), "2m", fill=DIM_COLOR, font=f_mono_lbl)
    draw.text((sb_x + 2 * ppm + 18, sb_y - 5), "图形比例尺（按图面尺寸实测）", fill=DIM_COLOR, font=f_cn_small)

    # ---------------- Right Sidebar: Title Block & Legends (x = 1385..1765)
    sx0, sx1 = 1388, 1766

    # 1) Title Block (y = 34..272)
    draw.rectangle([sx0, 34, sx1, 272], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    draw.rectangle([sx0, 34, sx1, 82], fill=(30, 41, 59))
    draw.text((sx0 + 18, 44), "水电与户型施工图", fill=(255, 255, 255), font=f_cn_title)
    draw.text((sx0 + 16, 94), f"项目：{sc['estate']}", fill=WALL_COLOR, font=f_cn_body)

    # Clean key-value parameters with monospace numbers
    tb_rows = [
        ("层高：", f"{d['h_ceil']}mm"),
        ("普通门高：", f"{d['h_door']}mm"),
        ("推拉门高：", f"{d['h_slide']}mm"),
        ("插座立管：", "1.50m"),
    ]
    ty = 128
    for k_txt, v_txt in tb_rows:
        draw.text((sx0 + 16, ty), k_txt, fill=DIM_COLOR, font=f_cn_body)
        draw.text((sx0 + 128, ty + 1), v_txt, fill=WALL_COLOR, font=f_mono_tb)
        ty += 29
    draw.text((sx0 + 16, 246), "标注：室内净尺寸（单位 mm）", fill=DIM_COLOR, font=f_cn_small)

    # 2) Electrical Symbol Legend (y = 290..660)
    draw.rectangle([sx0, 290, sx1, 665], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    draw.rectangle([sx0, 290, sx1, 328], fill=(241, 245, 249), outline=(148, 163, 184), width=1)
    draw.text((sx0 + 16, 298), "电气点位图例（1:1）", fill=WALL_COLOR, font=f_cn_head)

    sym_desc = {
        "五孔插座": "五孔插座（圆+双竖插孔）",
        "16A空调插座": "16A空调插座（方框+叉）",
        "防溅插座": "防溅插座（虚线方框+圆）",
        "单控开关": "单控开关（实心点+单斜杠）",
        "双控开关": "双控开关（实心点+双斜杠）",
    }
    ly = 362
    for st in SYM_TYPES:
        _draw_symbol(draw, st, sx0 + 36, ly, color=SYM_COLOR, fill_interior=None)
        draw.text((sx0 + 68, ly - 10), sym_desc[st], fill=WALL_COLOR, font=f_cn_body)
        ly += 54

    # 配电箱 legend row
    draw.rectangle([sx0 + 14, ly - 12, sx0 + 58, ly + 12], fill=(241, 245, 249), outline=WALL_COLOR, width=2)
    draw.text((sx0 + 24, ly - 8), "DB", fill=WALL_COLOR, font=f_mono_lbl)
    draw.text((sx0 + 68, ly - 10), "配电箱（各回路起点）", fill=WALL_COLOR, font=f_cn_body)

    # 3) Wiring & Junction Legend (y = 684..1165)
    draw.rectangle([sx0, 684, sx1, 1165], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    draw.rectangle([sx0, 684, sx1, 722], fill=(241, 245, 249), outline=(148, 163, 184), width=1)
    draw.text((sx0 + 16, 692), "强电回路与走线图例", fill=WALL_COLOR, font=f_cn_head)

    wire_rows = [
        (RED_WIRE, "照明回路（红线：开关）"),
        (BLUE_WIRE, "普通插座回路（蓝线：五孔）"),
        (GREEN_WIRE, "专线回路（绿线：空调/防溅）"),
    ]
    wy = 752
    for wcol, wtxt in wire_rows:
        draw.line([(sx0 + 16, wy), (sx0 + 58, wy)], fill=wcol, width=4)
        draw.text((sx0 + 70, wy - 10), wtxt, fill=WALL_COLOR, font=f_cn_body)
        wy += 42

    # Bridge-hop icon
    wy += 8
    hx = sx0 + 37
    draw.line([(hx, wy - 14), (hx, wy + 14)], fill=GREEN_WIRE, width=2)
    draw.line([(hx - 20, wy), (hx - 7, wy)], fill=BLUE_WIRE, width=3)
    draw.arc([hx - 7, wy - 7, hx + 7, wy + 7], start=180, end=360, fill=BLUE_WIRE, width=3)
    draw.line([(hx + 7, wy), (hx + 20, wy)], fill=BLUE_WIRE, width=3)
    draw.text((sx0 + 70, wy - 12), "过桥跳线：交叉不连通", fill=WALL_COLOR, font=f_cn_body)
    draw.text((sx0 + 70, wy + 10), "（仅示意跨线，不另计长）", fill=DIM_COLOR, font=f_cn_small)

    # Solid junction dot icon
    wy += 58
    draw.line([(hx - 20, wy), (hx + 20, wy)], fill=BLUE_WIRE, width=3)
    draw.line([(hx, wy), (hx, wy + 15)], fill=BLUE_WIRE, width=3)
    draw.ellipse([hx - 5, wy - 5, hx + 5, wy + 5], fill=BLUE_WIRE, outline=BLUE_WIRE)
    draw.text((sx0 + 70, wy - 10), "实心节点：回路分支连通", fill=WALL_COLOR, font=f_cn_body)

    # Explicit wiring calculation note box
    draw.rectangle([sx0 + 12, 990, sx1 - 12, 1152], fill=(248, 250, 252), outline=(203, 213, 225), width=1)
    note_lines = [
        "普通插座回路（蓝线）计长口径：",
        "1. 平面水平正交走线按图形比例尺实测；",
        "2. 蓝线所连每个五孔插座加立管 1.50m；",
        "3. 配电箱引出段已含基础包，不另计立管；",
        "4. 现场拍屏增减点位就近并线不改线长。",
    ]
    ny = 1002
    for idx_n, nl in enumerate(note_lines):
        draw.text((sx0 + 20, ny), nl, fill=WALL_COLOR if idx_n == 0 else DIM_COLOR, font=f_cn_small)
        ny += 28

    return im


# ---------------------------------------------------------------- render skewed revision photo

def _draw_hand_stroke(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    color: tuple[int, int, int],
    width: int,
    r,
) -> None:
    """Slightly jittered hand-drawn polyline."""
    jpts = [(x + r.uniform(-1.1, 1.1), y + r.uniform(-1.1, 1.1)) for x, y in pts]
    draw.line(jpts, fill=color, width=width, joint="curve")


def _draw_red_markings(bp_img: Image.Image, sc: dict[str, Any]) -> Image.Image:
    """Draw contractor's hand-drawn red-pen revisions onto a copy of the blueprint."""
    im = bp_img.copy()
    draw = ImageDraw.Draw(im)
    r = rng(sc["seed"], "X16_red_pen")

    ox, oy = sc["origin_px"]
    ppm = sc["px_per_m"]

    def mm_to_px(mx: int, my: int) -> tuple[int, int]:
        return (ox + mx * ppm // 1000, oy + my * ppm // 1000)

    f_pen = load_cn_font(22)
    f_void = load_cn_font(20)

    # 1) Red X cross-outs over deleted original symbols
    for s in sc["deleted_syms"]:
        sx, sy = mm_to_px(s["x"], s["y"])
        rad = 22
        _draw_hand_stroke(draw, [(sx - rad, sy - rad), (sx, sy), (sx + rad, sy + rad)], PEN_RED, 5, r)
        _draw_hand_stroke(draw, [(sx + rad, sy - rad), (sx, sy), (sx - rad, sy + rad)], PEN_RED, 5, r)

    # 2) Red circles + symbol + labels for 4 additions + 1 voided decoy
    all_adds = list(sc["red_additions"]) + [sc["voided_mark"]]
    for a in all_adds:
        ax, ay = mm_to_px(a["x"], a["y"])
        # Organic hand-drawn red circle (16-segment polyline)
        rad = 19
        cpts = []
        for k in range(17):
            ang = 2 * math.pi * k / 16.0
            rr = rad + r.uniform(-1.2, 1.2)
            cpts.append((ax + rr * math.cos(ang), ay + rr * math.sin(ang)))
        draw.line(cpts, fill=PEN_RED, width=4, joint="curve")

        # Draw the small CAD symbol icon in red inside the circle
        _draw_symbol(draw, a["type"], ax, ay, color=PEN_RED, fill_interior=None)

        # Callout label right beside the circle
        lbl = SYM_SHORT[a["type"]]
        bb = draw.textbbox((0, 0), lbl, font=f_pen)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if a["ldx"] >= 0:
            tx = ax + 24
        else:
            tx = ax - 24 - tw
        ty = ay - th // 2 - 2

        # Soft white halo behind red text so it's 100% readable even over faint lines
        draw.rectangle([tx - 3, ty - 2, tx + tw + 3, ty + th + 4], fill=BG_COLOR)
        draw.text((tx, ty), lbl, fill=PEN_RED, font=f_pen)

        if a["voided"]:
            # Cross out both circle and label with bold double strike-through + "作废按原图"
            bx0 = min(ax - rad - 4, tx - 4)
            bx1 = max(ax + rad + 4, tx + tw + 4)
            by0 = min(ay - rad, ty)
            by1 = max(ay + rad, ty + th)
            _draw_hand_stroke(draw, [(bx0, by0 + 4), ((bx0 + bx1) / 2, (by0 + by1) / 2), (bx1, by1 - 4)], PEN_RED, 5, r)
            _draw_hand_stroke(draw, [(bx0, by1 - 4), ((bx0 + bx1) / 2, (by0 + by1) / 2), (bx1, by0 + 4)], PEN_RED, 5, r)

            vtxt = "作废按原图"
            vbb = draw.textbbox((0, 0), vtxt, font=f_void)
            vtw, vth = vbb[2] - vbb[0], vbb[3] - vbb[1]
            vx = bx0
            vy = by1 + 6
            draw.rectangle([vx - 3, vy - 2, vx + vtw + 3, vy + vth + 4], fill=BG_COLOR)
            draw.text((vx, vy), vtxt, fill=PEN_RED, font=f_void)

    return im


def _render_phone_screen_photo(marked_bp: Image.Image, sc: dict[str, Any]) -> bytes:
    """Render realistic slightly-tilted/perspective phone photo of monitor showing marked blueprint."""
    r = rng(sc["seed"], "X16_photo")

    # Subtle cool LCD white-balance tint + tiny LCD micro-moiré on the screen before warping
    # Apply via fast channel scaling (C-speed PIL point)
    r_ch, g_ch, b_ch = marked_bp.split()
    r_ch = r_ch.point(lambda v: min(255, int(v * 0.975)))
    g_ch = g_ch.point(lambda v: min(255, int(v * 0.992)))
    b_ch = b_ch.point(lambda v: min(255, int(v * 1.015)))
    screen = Image.merge("RGB", (r_ch, g_ch, b_ch))

    # Build subtle low-res diagonal glare + edge vignette overlay (upscaled smoothly in C)
    gw, gh = 60, 40
    glare_data = bytearray(gw * gh)
    dark_data = bytearray(gw * gh)
    gx_center = r.uniform(0.15, 0.35) if (sc["seed"] % 2 == 0) else r.uniform(0.65, 0.85)
    gy_center = r.uniform(0.15, 0.35)
    for y in range(gh):
        ny = y / (gh - 1)
        for x in range(gw):
            nx = x / (gw - 1)
            dist2 = (nx - gx_center) ** 2 + (ny - gy_center) ** 2
            glare = int(max(0.0, 18.0 * math.exp(-dist2 * 5.5)))
            glare_data[y * gw + x] = glare
            # Gentle corner vignette
            r2 = (nx - 0.5) ** 2 + (ny - 0.5) ** 2
            vig = int(min(20.0, max(0.0, (r2 - 0.16) * 48.0)))
            dark_data[y * gw + x] = vig

    glare_img = Image.frombytes("L", (gw, gh), bytes(glare_data)).resize((BP_W, BP_H), RESAMPLE_BILINEAR)
    dark_img = Image.frombytes("L", (gw, gh), bytes(dark_data)).resize((BP_W, BP_H), RESAMPLE_BILINEAR)
    screen = ImageChops.add(screen, Image.merge("RGB", (glare_img, glare_img, glare_img)))
    screen = ImageChops.subtract(screen, Image.merge("RGB", (dark_img, dark_img, dark_img)))

    # Fast row-strip moiré (only 1 paste per 16 rows using a 1800x16 strip!)
    moire = Image.new("RGB", (BP_W, BP_H), (0, 0, 0))
    strip = Image.new("RGB", (BP_W, 16), (0, 0, 0))
    sd = ImageDraw.Draw(strip)
    for sy in range(0, 16, 4):
        sd.line([(0, sy), (BP_W - 1, sy)], fill=(4, 2, 5))
        sd.line([(0, sy + 2), (BP_W - 1, sy + 2)], fill=(1, 4, 2))
    for ty in range(0, BP_H, 16):
        moire.paste(strip, (0, ty))
    screen = ImageChops.subtract(screen, moire)

    # Compute 4 rotated + perspective-tilted screen corners inside 1500x1020
    cx, cy = PHOTO_W * 0.5, PHOTO_H * 0.5
    sw, sh = 1230.0, 820.0  # base 3:2 monitor screen inside 1500x1020
    rad = math.radians(sc["photo_angle_deg"])
    c_a, s_a = math.cos(rad), math.sin(rad)
    kx, ky = sc["photo_keystone"]

    # Local corners with mild keystone perspective
    local_pts = [
        (-sw * 0.5 + kx * 0.6, -sh * 0.5 - ky * 0.5),   # TL
        (sw * 0.5 - kx * 0.6, -sh * 0.5 + ky * 0.5),    # TR
        (sw * 0.5 + kx * 0.4, sh * 0.5 + ky * 0.3),     # BR
        (-sw * 0.5 - kx * 0.4, sh * 0.5 - ky * 0.3),    # BL
    ]
    screen_quad = [
        (cx + lx * c_a - ly * s_a, cy + lx * s_a + ly * c_a)
        for (lx, ly) in local_pts
    ]

    # Bezel quad (24px wider outside screen quad)
    bezel_local = [
        (lx + (-26 if lx < 0 else 26), ly + (-24 if ly < 0 else 30))
        for (lx, ly) in local_pts
    ]
    bezel_quad = [
        (cx + lx * c_a - ly * s_a, cy + lx * s_a + ly * c_a)
        for (lx, ly) in bezel_local
    ]

    # Dark ambient desk background
    photo = Image.new("RGB", (PHOTO_W, PHOTO_H), (22, 26, 33))
    pd = ImageDraw.Draw(photo)
    # Subtle monitor stand neck at bottom center
    pd.polygon([
        (cx - 75, PHOTO_H), (cx - 52, cy + sh * 0.5 + 16),
        (cx + 52, cy + sh * 0.5 + 16), (cx + 75, PHOTO_H),
    ], fill=(32, 37, 46))
    # Monitor bezel frame
    pd.polygon(bezel_quad, fill=(36, 41, 50), outline=(58, 65, 78))
    # Subtle green power LED on bottom-right bezel
    br_x, br_y = bezel_quad[2]
    bl_x, bl_y = bezel_quad[3]
    led_x = br_x - (br_x - bl_x) * 0.06
    led_y = br_y - (br_y - bl_y) * 0.06 - 10
    pd.ellipse([led_x - 3, led_y - 3, led_x + 3, led_y + 3], fill=(52, 211, 153))

    # Perspective warp blueprint screen into screen_quad
    src_corners = [(0.0, 0.0), (float(BP_W), 0.0), (float(BP_W), float(BP_H)), (0.0, float(BP_H))]
    coeffs = perspective_coeffs(screen_quad, src_corners)
    warped = screen.transform((PHOTO_W, PHOTO_H), TRANSFORM_PERSPECTIVE, coeffs, RESAMPLE_BICUBIC)

    # Crisp mask of screen_quad to composite cleanly onto bezel
    mask = Image.new("L", (PHOTO_W, PHOTO_H), 0)
    ImageDraw.Draw(mask).polygon(screen_quad, fill=255)
    photo.paste(warped, (0, 0), mask)

    # Slight phone-camera optical softness (very gentle) & save JPEG quality=82, subsampling=0
    buf = io.BytesIO()
    photo.save(buf, format="JPEG", quality=82, subsampling=0, optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- render chat log

def _render_chat_log(sc: dict[str, Any]) -> str:
    """Generate ~100 diverse, natural, NON-REPETITIVE everyday WeChat messages."""
    r = rng(sc["seed"], "X16_chat")

    owner = sc["owner"]
    foreman = sc["foreman"]
    designer = sc["designer"]
    sup = sc["supervisor"]
    mgr = sc["manager"]
    estate = sc["estate"]
    cancel = sc["chat_canceled_mark"]
    decoy_name = sc["decoy_name"]
    foreman_total = sc["foreman_claimed_total_cents"] / 100.0

    # Pool of genuinely distinct everyday Chinese renovation messages grouped by construction stage
    phase1_noise = [
        (mgr, "各位好，明天早上八点物业允许进场打拆和弹线定位，电梯保护膜我一早带师傅先贴好。"),
        (owner, "收到，物业装修许可证我昨晚已经贴在入户门外侧透明袋里了，门卫那边也报备过车牌。"),
        (foreman, "早上好，水电老周和两个小工已经到了，先把强弱电箱位置和开关插座底盒高度弹墨线标出来。"),
        (designer, "提醒一下客厅沙发背景墙插座离地统一按 35cm，电视柜那几个五孔插座放 45cm 方便藏插排。"),
        (owner, "床头两侧插座和双控开关按 65cm 留吧，我家买的床头柜大概 55cm 高，刚好不被挡住。"),
        (foreman, "没问题，床头我都记 65cm 了，空调 16A 插座按挂机离顶 45cm 预留，客厅柜机放右下角离地 40cm。"),
        (sup, "刚到现场转了一圈，入户强电箱原来的空开标号有点乱，等会儿让电工师傅用万用表重新捋一遍。"),
        (owner, "辛苦何工帮忙盯着点，开发商原配的弱电箱实在太小，光猫和路由器放一起怕散热不行。"),
        (designer, "弱电箱下面可以顺手留个检修口或者在旁边鞋柜里预埋一根 50 管穿网线，后面放路由器美观多了。"),
        (mgr, "水电辅材刚送到小区南门了，联塑的线管和阻燃电线，物业不让大货车进地库，小推车拉两趟上楼。"),
        (foreman, "电线我核对过合格证和防伪码了，2.5 平方和 4 平方都是足方纯铜，照片我拍两张留个底。"),
        (owner, "好的谢谢师傅，对了楼下 1102 邻居刚才私聊我说中午十二点到两点家里老人午休，尽量别用电锤。"),
        (foreman, "理解理解，咱们严格按物业规定，中午十二点整准时停敲，下午两点以后再开槽。"),
        (sup, "刚才拿空鼓锤敲了一遍原墙面，次卧飘窗台下面有一小块巴掌大的空鼓，已画粉笔圈标记。"),
        (mgr, "记下来了，等瓦工进场前一起铲掉重抹水泥砂浆，这个在原墙基层修补里顺手就处理了。"),
        (owner, "太细心了，顺便问下开槽灰尘大不大，我周末带点矿泉水和饮料过去慰问一下各位师傅。"),
        (foreman, "不用客气哥，现场都有饮水机，就是门窗记得别关太死，通通风干得快。"),
        (designer, "厨房水槽下面的净水器位置确认一下，防溅插座留两个够不够？还要不要接垃圾处理器？"),
        (owner, "垃圾处理器不装了，就装一台厨下反渗透净水器，留两个防溅插座绰绰有余。"),
        (foreman, "明白，另外卫生间智能马桶的防溅插座我放坑距右侧 30cm 离地 40cm，不会挡住角阀。"),
        (sup, "卫生间等电位端子盒我看了在原位，电工记得拉一根黄绿双色接地线接过去别封死了。"),
        (foreman, "放心，等电位肯定接，每次验收监理都要查这个。"),
        (owner, "另外问一下空调铜管穿墙孔需要提前联系物业打孔吗？我怕打到外墙保温层或者剪力墙钢筋。"),
        (mgr, "水电定位完我帮您统一约小区熟悉的专业水钻师傅，带集水袋不脏墙面，孔位都会避开承重梁。"),
        (designer, "主卧和次卧空调孔位记得往内低外高斜一点，这样下雨天雨水绝对不会顺着管子倒灌进来。"),
        (foreman, "老规矩了，外斜坡度每次都盯水钻师傅拿水平尺比着打。"),
        (owner, "客厅电视墙下面留了一根 50 毫米的暗埋 PVC 穿线管对吧？以后机顶盒和游戏机线全藏里面。"),
        (foreman, "对，50 管弯头用的是两个 45 度大弯拼接的，HDMI 线插头一穿就过不卡壳。"),
    ]

    # Phase 2: Site walkthrough + skewed photo revision + voided mark + base-package confirmation + red herring
    phase2_noise_a = [
        (owner, "今天下班绕过去看了一眼，横平竖直的线槽开得挺利索，就是阳台洗衣机排水管好像离墙有点远。"),
        (foreman, "那个是开发商原来的立管位置，后面贴砖包立管顺带做一个小小壁龛，管子全藏里面就不突兀了。"),
        (mgr, "明天上午十点厂家来打水管水压测试，压力打到 0.8MPa 保压半小时，业主有空可以过来旁站。"),
        (owner, "明早我要开季度复盘会走不开，麻烦监理师傅帮我看一下压力表掉不掉压，拍张表盘照片发群里就行。"),
        (sup, "包在我身上，明天打压完我会把管路图和压力表读数一起发上来，顺便复查一下冷热水管间距。"),
        (designer, "对了大家注意下，原户型图里客厅筒灯开孔位置等木工吊顶前我再出个精确灯位图，先按这版留线头。"),
    ]

    # Red herring thread (unrelated self-bought smart lock / downlights / tile upgrade debate)
    red_herring_variants = [
        [
            (owner, "顺便问一下大家，客厅地砖我媳妇看中 750x1500 的柔光大板，比原来 800x800 好看好多，要不要换？"),
            (designer, "柔光大板确实显空间大，但人工铺贴费和大板瓷砖胶比 800 砖贵一截，而且楼梯拐角搬运要注意别磕角。"),
            (foreman, "如果换大板的话瓦工师傅得按大板工艺加钱，光搬运费和瓷砖胶就得多出两千多块。"),
            (owner, "嘶，那算了算了，800x800 密缝连纹铺出来也挺耐看，还是别折腾预算了，地砖就不改规格了。"),
            (mgr, "明智，省下来的预算拿去买好一点的床垫和沙发实用多了。"),
            (owner, "另外走廊和客厅的防眩射灯我在旗舰店趁满减自己下单了，商家包上门安装，就不走工长这边增项了。"),
            (foreman, "行，灯具你自购的话我这边只负责留好灯线头，不收安装费。"),
        ],
        [
            (owner, "家里老人提了一嘴，说入户门想顺手换成带人脸识别的智能门锁，师傅这边能帮装吗？"),
            (mgr, "智能门锁一般买品牌官方都免费包首次上门安装，而且他们带专门开导向片的工具，比电工装得稳。"),
            (owner, "对哦，那我直接网购等油漆完硬装保洁后再约品牌师傅上门装，免得施工期间沾满腻子灰。"),
            (designer, "没错，门锁、花洒、智能晾衣架这些成品安装统统留到乳胶漆结束以后最保险。"),
            (owner, "还有厨房吊顶铝扣板和凉霸我也自己在建材城订了全包套餐，不放进咱们半包结算里。"),
            (foreman, "好的记下了，厨房吊顶和灯具你自理，我这边不计费用。"),
        ],
    ]
    red_herring = red_herring_variants[sc["seed"] % len(red_herring_variants)]

    # Signal A: Photo revision uploaded + voided mark explanation
    photo_msgs = [
        (foreman, "[图片: 现场变更拍屏.jpg]"),
        (foreman, "刚在电脑施工图上把咱们现场碰过头要改的开关插座用红笔标完拍了一张，里面打叉划掉写着“作废按原图”那个是我刚才标错位置自己划掉的，其他红笔叉掉的和新加的都按图上走。"),
        (owner, "收到，我先存手机里晚上回家跟家里人再对着户型仔细看看，有变动这两天群里说。"),
        (sup, "水电管路隐蔽验收基本合格，蓝线插座回路的线管固定卡扣间距也都达标，可以准备封槽了。"),
    ]

    phase2_noise_b = [
        (mgr, "沙子水泥和背胶今天下午三点送到，物业让走地下二层货梯，电梯押金我先垫付了。"),
        (foreman, "卫生间刚刷完第一遍刚性防水，墙面按 1.8 米淋浴区刷高，地面柔韧性防水明天干透再刷第二遍。"),
        (owner, "阳台洗衣机地漏周围也帮忙顺手刷一遍防水吧，万一洗衣机排水管松脱也不至于渗到楼下。"),
        (foreman, "已经刷上了，阳台靠洗衣机这头墙角反高 30cm 都做了防水加强，闭水试验一起测。"),
        (sup, "闭水试验满 48 小时我去楼下 1102 卫生间和阳台顶棚看过了，干爽无水印，物业也在验收单上签字了。"),
        (owner, "太好了，漏水是头等大事，过了闭水心里踏实一半。"),
        (designer, "瓷砖排版图发瓦工师傅了，卫生间干区地砖对缝铺，墙砖压地砖记得留好最下面一排最后收口。"),
        (foreman, "瓦工老李手艺稳得很，海棠角倒角用 45 度磨边机磨完再拿美缝填，比阳角条好看多了。"),
    ]

    # Signal B: Base-package confirmation (defeating decoy_name in Excel!)
    base_pkg_msgs = [
        (owner, f"对了师傅，我翻了翻之前的清单，问下“{decoy_name}”这块后面要不要单独算增项费呀？"),
        (designer, f"不用担心，我刚核对了签约时的半包明细表，{decoy_name}已经含在咱们的基础半包合同里了，最后增项结算不再另收费。"),
        (foreman, f"对对，{decoy_name}是基础包自带的工序，放心不额外算钱。"),
    ]

    phase3_noise_a = [
        (mgr, "昨天晚上降温有点潮，大家如果去工地看进度记得把西边窗户关小缝通风，别开太大怕瓷砖风干太快空鼓。"),
        (owner, "周末我过去看厨卫瓷砖已经贴了大半，浅灰柔光砖配白色美缝质感真不错，就是厨房烟道止逆阀记得装紧点。"),
        (foreman, "止逆阀我用免钉胶加铝箔胶带双层密封的，炒菜绝对不会串味。"),
        (sup, "瓦工铺贴抽检了二十几块砖，只有厨房门边上一块边角轻微空鼓，老李当场灌浆处理好了。"),
        (designer, "木工吊顶石膏板接缝记得留 V 型倒角，转角一律用整张七字板裁切，防止以后热胀冷缩开裂。"),
        (foreman, "全屋都是轻钢龙骨加双层石膏板防裂工艺，自攻丝眼过两天油工进场全点防锈漆。"),
        (owner, "对了客厅窗帘盒宽度留了多少？我打算装电动双轨，一条纱帘一条遮光布。"),
        (designer, "窗帘盒净宽留了 22cm，单轨双轨电动轨道都放得下，电机电源线刚才电工也预留好在右侧了。"),
    ]

    # Signal C: Chat override canceling ONE specific red-pen addition from 现场变更拍屏.jpg
    cancel_msgs = [
        (owner, f"对了师傅，前几天那张变更拍屏里{cancel['room']}新加的那个{cancel['type']}，我跟爱人反复比划家具尺寸，觉得装那儿太挤还是不要了，按原图来就行。"),
        (foreman, f"收到没问题，拍屏里{cancel['room']}加的那个{cancel['type']}我从清单里划掉不装了，按原施工图走。"),
        (designer, "嗯，那边空出来摆斗柜或者绿植确实清爽一些。"),
    ]

    phase3_noise_b = [
        (mgr, "美缝师傅约在后天周四上门清缝，清完缝得吹干一天周五再打聚脲彩砂。"),
        (owner, "聚脲美缝选哑光亚浅灰吧，我拿色卡对着砖比过，几乎和砖面融为一体不会发黄。"),
        (foreman, "行，美缝做完我就让瓦工把全屋地膜铺起来做成品保护，接着油工进场刮石膏找平。"),
        (sup, "油工进场前我核了一下墙固涂刷情况，涂得挺均匀，阴阳角PVC护角条都挂了激光水平仪。"),
        (owner, "这几天预报有小雨，第一遍腻子别急着赶工，宁可多晾两天干透再刮第二遍。"),
        (foreman, "必须干透，我带了墙面含水率检测仪，低于 10% 才打磨上底漆，不然以后起泡返工我比你还头疼。"),
        (designer, "乳胶漆色号确认一下，客厅和卧室咱们还是用之前选好的浅珍珠白可可蛋奶调浅 30% 那款对吧？"),
        (owner, "对，就按试色板左边那块涂，大面积上墙显得亮堂又不会像纯白那样刺眼。"),
        (mgr, "对了，门厂那边说明天上午十点派师傅上门复尺卧室木门洞口，工长这边留个人开门就行。"),
        (foreman, "我在工地，门洞高度和墙厚我提前拿激光测距仪复过一遍，垂直度都没问题。"),
        (owner, "木门合页我让他们升级成静音磁吸锁加加厚不锈钢合页了，门套线选极窄 4cm 同色哑光白。"),
        (designer, "极窄门套配咱们这套浅色乳胶漆特别显层高，踢脚线也可以做成 4cm 极简平贴款。"),
        (owner, "顺便问下橱柜台面大概什么时候能复尺？等厨卫墙砖美缝做完就可以约吗？"),
        (mgr, "美缝干透第二天就能约橱柜复尺，顺带把集成灶和洗碗机的具体尺寸图发给瓦工核一下预留位。"),
        (foreman, "洗碗机那边我提前留了进水角阀和排水三通，到时候直接插管拧紧就能用。"),
    ]

    # Signal D: Paint room scope rule (kitchen & bath full-tiled; balcony parameterized by seed!)
    if not sc["balcony_painted"]:
        paint_rule_msgs = [
            (owner, "顺便最终确认一下乳胶漆刷漆范围：厨房和卫生间本来就是满贴到顶瓷砖不刷漆，阳台墙面我跟家里商量完也决定全墙贴防潮墙砖，不刷乳胶漆了，以后洗衣机溅水好擦。"),
            (foreman, "明白收到，那全屋墙面乳胶漆就只刷客厅、主卧和次卧三间，厨房、卫生间和阳台全贴瓷砖都不刷乳胶漆。"),
            (designer, "好的，阳台墙砖补料单我一会儿算好面积发你，损耗按 8% 备就行。"),
        ]
    else:
        paint_rule_msgs = [
            (owner, "顺便最终确认一下乳胶漆刷漆范围：厨房和卫生间满贴到顶瓷砖肯定不刷漆，阳台墙面算了算贴砖超预算，还是按原方案刷防潮乳胶漆吧。"),
            (foreman, "好的没问题，那全屋墙面乳胶漆就刷客厅、主卧、次卧和阳台四间，厨房和卫生间贴瓷砖不刷乳胶漆。"),
            (designer, "行，阳台记得让油工用抗碱防霉底漆多滚一遍，晒太阳耐候性好。"),
        ]

    phase4_noise = [
        (mgr, "定制柜设计师刚在群外联系我，说明天下午油工打磨完可以顺便过来复尺衣柜和橱柜洞口。"),
        (owner, "好嘞，我明天请两小时假也过去一趟，顺便看看油漆试色和强弱电面板款式。"),
        (sup, "刚刚手电筒斜照检查了三遍腻子打磨平整度，客厅电视墙和主卧床头墙误差都在 2mm 以内，可以滚涂底漆了。"),
        (foreman, "底漆刚滚完，明天上午滚第一遍面漆，后天第二遍面漆完工，开关面板也差不多同步安装。"),
        (owner, "开关面板我买的是无边框磨砂白，已经寄到小区驿站了，明天顺路拎上去放在客厅纸箱里。"),
        (foreman, "收到，面板装完我拿相位检测仪把全屋每个插座都挨个捅一遍，确保左零右火地线正常。"),
        (mgr, "全屋垃圾清运车明天傍晚来拉最后一车建筑废料，楼道公区我会安排保洁顺手拖干净。"),
        (owner, "辛苦大家这大半个月忙前忙后了，眼看着毛坯一点点变成新家的样子挺开心的。"),
        (designer, "硬装底子打得很扎实，后面家具窗帘软装一进场效果肯定出片！"),
        (sup, "开关面板通电和乳胶漆表观验收都通过了，剩下的就是业主和工长这边把水电和乳胶漆增项账目核对清楚。"),
    ]

    # Signal E: Foreman sends final quote and states exact claimed total
    closing_msgs = [
        (foreman, f"[文件: {QUOTE_NAME}]"),
        (foreman, f"哥，水电点位、蓝线走线和墙面乳胶漆的最终增项报价单做好发群里了，这次申请结算合计 {foreman_total:.2f} 元，你抽空对着图纸和群记录核对一下，没问题这两天转我就行。"),
        (owner, "收到，东西有点杂，我这两天把图纸、拍屏和账单一项项核清楚再回复你哈。"),
    ]

    # Slightly shuffle non-dependent chit-chat within each stage so chat order varies naturally by seed
    # while preserving logical chronology!
    def _mild_shuffle(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
        # Shuffle in pairs so Q&A stays coherent!
        pairs = [items[i : i + 2] for i in range(0, len(items), 2)]
        r.shuffle(pairs)
        out: list[tuple[str, str]] = []
        for p in pairs:
            out.extend(p)
        return out

    timeline = (
        _mild_shuffle(phase1_noise)
        + _mild_shuffle(phase2_noise_a)
        + photo_msgs
        + red_herring
        + _mild_shuffle(phase2_noise_b)
        + base_pkg_msgs
        + _mild_shuffle(phase3_noise_a)
        + cancel_msgs
        + _mild_shuffle(phase3_noise_b)
        + paint_rule_msgs
        + _mild_shuffle(phase4_noise)
        + closing_msgs
    )

    # Assign realistic monotonically increasing timestamps across ~22 days (Nov 5 - Nov 28, 2026)
    lines = [
        f"# 微信群聊天记录：{estate} 装修施工沟通群",
        f"# 导出时间：2026-11-28 21:30",
        "",
    ]
    day = 5
    hour = 8
    minute = 15
    total_msgs = len(timeline)
    for idx, (sender, msg) in enumerate(timeline):
        # Spread smoothly across Nov 5..28
        target_day = 5 + (idx * 23) // max(1, total_msgs - 1)
        if target_day > day:
            day = target_day
            hour = r.randint(8, 10)
            minute = r.randint(3, 52)
        else:
            step = r.randint(4, 38)
            minute += step
            while minute >= 60:
                minute -= 60
                hour += 1
            if hour >= 22:
                hour = 21
                minute = min(58, minute)
        lines.append(f"[2026-11-{day:02d} {hour:02d}:{minute:02d}] {sender}：{msg}")

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- render Excel quote

def _render_quote_xlsx(sc: dict[str, Any]) -> bytes:
    """Write 工长增项报价单.xlsx purely via lib.xlsx into memory bytes."""
    up = sc["unit_prices"]
    fc = sc["foreman_counts"]
    frc = sc["foreman_row_cents"]

    rows: list[list[Any]] = [
        [C(f"{sc['estate']} 水电及墙面乳胶漆最终增项报价单", bold=True)],
        [
            f"施工负责人：{sc['foreman']}",
            None,
            "报价日期：2026-11-28",
            None,
            "结算币种：人民币(元)",
            None,
            None,
        ],
        [
            C("序号", bold=True),
            C("项目名称", bold=True),
            C("单位", bold=True),
            C("单价(元)", bold=True),
            C("工长报量", bold=True),
            C("小计(元)", bold=True),
            C("结算口径说明", bold=True),
        ],
    ]

    for idx, st in enumerate(SYM_TYPES, start=1):
        rows.append([
            idx,
            SYM_QUOTE_NAMES[st],
            "个",
            C(up[st], fmt="0.00"),
            fc[st],
            C(frc[st] / 100.0, fmt="0.00"),
            "按全屋最终实装点位结算",
        ])

    # Row 9: Blue circuit wire
    rows.append([
        6,
        "普通插座回路穿管布线（蓝色回路）",
        "米",
        C(up["wire"], fmt="0.00"),
        C(sc["foreman_wire_m_x100"] / 100.0, fmt="0.00"),
        C(frc["wire"] / 100.0, fmt="0.00"),
        "按原施工图蓝色普通插座回路实绘路径计（水平正交走线+蓝线所连插座端点竖向立管1.50m/个，配电箱端不另计；拍屏点位微调就近并线不改线长）",
    ])

    # Row 10: Wall latex paint
    rows.append([
        7,
        "墙面乳胶漆涂刷（含基层找平及一底两面）",
        "㎡",
        C(up["paint"], fmt="0.00"),
        C(sc["foreman_paint_m2_x100"] / 100.0, fmt="0.00"),
        C(frc["paint"] / 100.0, fmt="0.00"),
        "仅墙面不含顶面；按实刷乳胶漆房间的室内四面净墙面积计算，扣减所在墙面门洞及窗洞（两间均刷漆的互通门洞两侧各自扣减）",
    ])

    # Row 11: Decoy item already included in base package!
    rows.append([
        8,
        sc["decoy_name"],
        "项",
        C(sc["decoy_price"], fmt="0.00"),
        1,
        C(frc["decoy"] / 100.0, fmt="0.00"),
        "现场收口增项",
    ])

    # Row 12: Bottom total (contains subtle hardcoded arithmetic slip!)
    rows.append([
        C("合计", bold=True),
        C("工长本次申请结算总金额（应付合计）", bold=True),
        "",
        "",
        "",
        C(sc["foreman_claimed_total_cents"] / 100.0, fmt="0.00", bold=True),
        "请核对后按此金额安排结款",
    ])

    sh = Sheet(
        name="增项结算报价单",
        rows=rows,
        merged=["A1:G1", "A2:B2", "C2:D2", "E2:G2"],
        col_widths={"A": 8, "B": 36, "C": 8, "D": 12, "E": 12, "F": 15, "G": 58},
    )

    # Write via temp path or BytesIO? lib.xlsx.write_xlsx takes a path, so write to a deterministic temp file
    # Wait: better, write directly in build_artifacts using tempfile.TemporaryDirectory!
    import tempfile
    with tempfile.TemporaryDirectory(prefix="x16_xlsx_") as td:
        p = Path(td) / QUOTE_NAME
        write_xlsx(p, [sh])
        return p.read_bytes()


# ---------------------------------------------------------------- public build API

def build_artifacts(seed: int) -> dict[str, bytes]:
    """Deterministically generate all 4 files as exact bytes."""
    sc = _build_scenario(seed)
    bp_img = _render_blueprint_image(sc)
    bp_buf = io.BytesIO()
    bp_img.save(bp_buf, format="PNG", compress_level=6)
    bp_bytes = bp_buf.getvalue()

    marked_bp = _draw_red_markings(bp_img, sc)
    photo_bytes = _render_phone_screen_photo(marked_bp, sc)

    chat_bytes = _render_chat_log(sc).encode("utf-8")
    xlsx_bytes = _render_quote_xlsx(sc)

    return {
        BP_NAME: bp_bytes,
        PHOTO_NAME: photo_bytes,
        CHAT_NAME: chat_bytes,
        QUOTE_NAME: xlsx_bytes,
    }


def render(workdir: Path, seed: int) -> None:
    artifacts = build_artifacts(seed)
    for rel, data in artifacts.items():
        write(workdir / rel, data)
