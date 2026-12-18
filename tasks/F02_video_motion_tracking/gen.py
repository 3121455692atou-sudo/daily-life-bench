"""Generator and constructive ground truth for F02 (video_motion_tracking)."""
from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write

W, H = 854, 480
FPS = 15
DURATION = 26
N_FRAMES = FPS * DURATION  # 390 frames

VIDEO_NAME = "监控录像.mp4"
NOTE_NAME = "值班说明.txt"

# Zone geometry
OSD_H = 34
SCAN_BOX = (18, 52, 162, 424)
TUNNEL_BOX = (182, 52, 254, 424)
TUNNEL_MID_X = 218

SHELVES = {
    "A": (674, 54, 838, 160),
    "B": (674, 184, 838, 290),
    "C": (674, 314, 838, 420),
}
SHELF_CY = {"A": 114, "B": 244, "C": 374}
SLOT_X = (722, 794)
EXIT_BOX = (450, 428, 596, 480)

BOX_W, BOX_H = 48, 36

ID_LETTERS = list("ACEFHKMNPRTWXY")
ID_DIGITS = list("234679")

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


def _pick_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def load_fonts() -> dict[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    return {
        "cn_14": _pick_font(CN_FONT_CANDIDATES, 14),
        "cn_16": _pick_font(CN_FONT_CANDIDATES, 16),
        "cn_20": _pick_font(CN_FONT_CANDIDATES, 20),
        "mono_16": _pick_font(MONO_FONT_CANDIDATES, 16),
        "mono_18": _pick_font(MONO_FONT_CANDIDATES, 18),
        "mono_20": _pick_font(MONO_FONT_CANDIDATES, 20),
        "mono_22": _pick_font(MONO_FONT_CANDIDATES, 22),
    }


def _fmt_hms(total_sec: int) -> str:
    s = total_sec % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def _eval_waypoints(wps: list[tuple[float, float, float]], t: float) -> tuple[float, float] | None:
    if t < wps[0][0] or t > wps[-1][0]:
        return None
    for i in range(len(wps) - 1):
        t0, x0, y0 = wps[i]
        t1, x1, y1 = wps[i + 1]
        if t0 <= t <= t1:
            if t1 <= t0:
                return (x1, y1)
            u = (t - t0) / (t1 - t0)
            return (x0 + (x1 - x0) * u, y0 + (y1 - y0) * u)
    return (wps[-1][1], wps[-1][2])


def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "F02_spec")
    letters = r.sample(ID_LETTERS, 6)
    digits = r.sample(ID_DIGITS, 6)
    ids = [f"{a}{b}" for a, b in zip(letters, digits)]

    orig_shelf = r.choice(["A", "B"])
    other_shelf = "B" if orig_shelf == "A" else "A"
    retract_dest = r.choice(["C", "EXIT"])
    retract_start_t = r.choice([18.6, 19.4, 20.2])

    # Glitch window: 0.80s (12 frames) around t=11.0..12.2s
    glitch_start_f = r.choice([165, 171])  # 11.0s or 11.4s
    glitch_end_f = glitch_start_f + 12     # exact 0.80s (12 frames)

    # OSD base clock and Beijing offset (offset 135..405s so ignoring offset always fails!)
    osd_base_h = r.randint(9, 16)
    osd_base_m = r.randint(12, 48)
    osd_base_s_part = r.randint(5, 50)
    osd_start_s = osd_base_h * 3600 + osd_base_m * 60 + osd_base_s_part

    offset_dir = r.choice(["fast", "slow"])
    offset_min = r.randint(2, 6)
    offset_sec_part = r.randint(12, 52)
    offset_total = offset_min * 60 + offset_sec_part

    date_str = r.choice(["2026-11-16", "2026-11-18", "2026-11-21"])

    orig_y = SHELF_CY[orig_shelf]
    other_y = SHELF_CY[other_shelf]
    c_y = SHELF_CY["C"]

    # Build 6 smooth, collision-free trajectories with 3 crossings, 1 retraction, 1 pass-by,
    # and clean constant-velocity straight motion through the glitch window [11.0..12.2s]!
    #
    # Box 0 (stay -> B slot 2) & Box 1 (stay -> A slot 2): Crossing #1 in sorting bay (t=3.6..8.2s)
    # Both settle into shelves by t=10.2s (before glitch!).
    wp0 = [
        (0.4, -20.0, 114.0),
        (1.0, 90.0, 114.0),
        (2.2, 90.0, 114.0),      # 1.2s scan pause
        (3.8, 280.0, 114.0),     # exits tunnel blank
        (7.4, 580.0, 244.0),     # Crossing #1 (diagonal down-right)
        (9.2, float(SLOT_X[1]), 244.0),
        (26.0, float(SLOT_X[1]), 244.0),
    ]
    wp1 = [
        (1.4, -20.0, 374.0),
        (2.0, 90.0, 374.0),
        (3.2, 90.0, 374.0),      # 1.2s scan pause
        (4.8, 280.0, 374.0),     # exits tunnel blank
        (8.4, 580.0, 114.0),     # Crossing #1 (diagonal up-right, staggered 1.0s behind Box 0!)
        (10.2, float(SLOT_X[1]), 114.0),
        (26.0, float(SLOT_X[1]), 114.0),
    ]

    # Box 2 (RETRACTED): enters middle lane, crosses with Box 3 (Crossing #2),
    # cruises straight during glitch [10.4..13.8s] into orig_shelf slot 1,
    # dwells until retract_start_t, pulls straight left out of orig_shelf,
    # and relocates to C slot 1 or exits via bottom return lane!
    retract_pull_end_t = retract_start_t + 1.2  # moves 722 -> 578 (speed 120 px/s)
    # Exact boundary crossing at x = 674:
    retract_leave_t = retract_start_t + (SLOT_X[0] - SHELVES[orig_shelf][0]) / 120.0

    wp2 = [
        (3.2, -20.0, 244.0),
        (3.8, 90.0, 244.0),
        (5.0, 90.0, 244.0),      # 1.2s scan pause
        (6.6, 280.0, 244.0),     # exits tunnel blank
        (9.0, 420.0, float(orig_y)),  # curves toward orig_shelf row
        (13.6, float(SLOT_X[0]), float(orig_y)),  # straight constant velocity across glitch [11.0..12.2s]!
        (retract_start_t, float(SLOT_X[0]), float(orig_y)),  # dwells >= 3.2s inside orig_shelf!
        (retract_pull_end_t, 578.0, float(orig_y)),  # pulls out of orig_shelf!
    ]
    if retract_dest == "C":
        wp2.extend([
            (retract_pull_end_t + 1.8, 578.0, float(c_y)),
            (retract_pull_end_t + 3.0, float(SLOT_X[0]), float(c_y)),
            (26.0, float(SLOT_X[0]), float(c_y)),
        ])
    else:
        wp2.extend([
            (retract_pull_end_t + 1.6, 522.0, 350.0),
            (retract_pull_end_t + 3.2, 522.0, 520.0),  # exits cleanly via 退件通道!
        ])

    # Box 3 (stay -> other_shelf slot 1): starts on opposite vertical lane from other_shelf,
    # crosses with Box 2 (Crossing #2), cruises straight diagonally across glitch [9.8..14.6s],
    # and lands in other_shelf slot 1!
    b3_start_y = 374.0 if other_shelf == "A" else 114.0
    wp3 = [
        (4.8, -20.0, b3_start_y),
        (5.4, 90.0, b3_start_y),
        (6.6, 90.0, b3_start_y),     # 1.2s scan pause
        (8.2, 280.0, b3_start_y),    # exits tunnel blank
        (14.4, 620.0, float(other_y)),  # long straight diagonal across glitch [11.0..12.2s]!
        (15.6, float(SLOT_X[0]), float(other_y)),
        (26.0, float(SLOT_X[0]), float(other_y)),
    ]

    # Box 4 (PASS-BY trap -> hovers near orig_shelf/other_shelf then exits bottom):
    # Enters scan zone at t=6.8s, pauses 7.4..8.6s, exits tunnel at 10.2s,
    # cruises straight across glitch [10.2..14.2s] to (605, mid_near_y) right outside shelves,
    # pauses briefly outside shelf line (x=612 < 674), then turns down and exits via 退件通道!
    # Keep pass-by y vertically separated from Box 2 & Box 3 during glitch:
    b4_start_y = 114.0 if b3_start_y == 374.0 else 374.0
    # During glitch (11.0..12.2s):
    # - Box 2 is around x=520..595, y=orig_y
    # - Box 3 is around x=435..500, y=mid (~244)
    # - Box 4 is around x=330..405, y=b4_start_y -> well separated (>110px) from both!
    passby_y = 186.0 if orig_shelf == "B" else 312.0  # right outside A/B corridor, never inside any shelf!
    wp4 = [
        (6.4, -20.0, b4_start_y),
        (7.0, 90.0, b4_start_y),
        (8.2, 90.0, b4_start_y),      # 1.2s scan pause
        (9.8, 280.0, b4_start_y),     # exits tunnel blank right before glitch
        (13.6, 480.0, b4_start_y),    # straight horizontal across glitch [11.0..12.2s]!
        (15.0, 616.0, passby_y),      # approaches right up outside shelf edge (x=616 < 674)!
        (15.6, 616.0, passby_y),      # brief hover outside shelf (never enters!)
        (17.0, 495.0, 345.0),         # turns toward 退件通道 (Crossing #3 with Box 5!)
        (18.6, 495.0, 520.0),         # exits off bottom edge!
    ]

    # Box 5 (stay -> C slot 2): enters right after glitch ends, crosses behind Box 4 (Crossing #3),
    # and reaches C slot 2 (794, 374) by t=20.4s BEFORE retracted Box 2 arrives at C slot 1!
    b5_start_y = 244.0
    wp5 = [
        (12.4, -20.0, b5_start_y),
        (13.0, 90.0, b5_start_y),
        (14.2, 90.0, b5_start_y),     # 1.2s scan pause
        (15.8, 280.0, b5_start_y),    # exits tunnel blank
        (18.4, 560.0, float(c_y)),    # Crossing #3 (passes smoothly behind Box 4 heading down!)
        (20.4, float(SLOT_X[1]), float(c_y)),
        (26.0, float(SLOT_X[1]), float(c_y)),
    ]

    tracks = [
        {"id": ids[0], "role": "stay_B2", "final_shelf": "B", "wps": wp0},
        {"id": ids[1], "role": "stay_A2", "final_shelf": "A", "wps": wp1},
        {"id": ids[2], "role": "retracted", "orig_shelf": orig_shelf, "final_shelf": retract_dest, "wps": wp2},
        {"id": ids[3], "role": "stay_other1", "final_shelf": other_shelf, "wps": wp3},
        {"id": ids[4], "role": "passby", "final_shelf": "EXIT", "wps": wp4},
        {"id": ids[5], "role": "stay_C2", "final_shelf": "C", "wps": wp5},
    ]

    # Sanity-assert minimum inter-box separation across all 390 frames
    min_sep = 1e9
    for f in range(N_FRAMES):
        t = f / FPS
        pts = []
        for tr in tracks:
            p = _eval_waypoints(tr["wps"], t)
            if p is not None and 0 <= p[0] <= W and 0 <= p[1] <= H:
                pts.append(p)
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                if d < min_sep:
                    min_sep = d
    if min_sep < 58.0:
        raise RuntimeError(f"seed={seed}: boxes too close (min_sep={min_sep:.1f}px)")

    osd_leave_s = osd_start_s + int(round(retract_leave_t))
    if offset_dir == "fast":
        beijing_leave_s = osd_leave_s - offset_total
    else:
        beijing_leave_s = osd_leave_s + offset_total

    a_final = sorted(tr["id"] for tr in tracks if tr["final_shelf"] == "A")
    b_final = sorted(tr["id"] for tr in tracks if tr["final_shelf"] == "B")

    return {
        "seed": seed,
        "date_str": date_str,
        "tracks": tracks,
        "orig_shelf": orig_shelf,
        "other_shelf": other_shelf,
        "retract_dest": retract_dest,
        "retract_id": ids[2],
        "retract_start_t": retract_start_t,
        "retract_leave_t": retract_leave_t,
        "glitch_start_f": glitch_start_f,
        "glitch_end_f": glitch_end_f,
        "osd_start_s": osd_start_s,
        "osd_leave_s": osd_leave_s,
        "beijing_leave_s": beijing_leave_s,
        "offset_dir": offset_dir,
        "offset_min": offset_min,
        "offset_sec_part": offset_sec_part,
        "offset_total": offset_total,
        "a_final": a_final,
        "b_final": b_final,
        "min_sep": round(min_sep, 1),
    }


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    return {
        "a_final": s["a_final"],
        "b_final": s["b_final"],
        "retract_id": s["retract_id"],
        "orig_shelf": s["orig_shelf"],
        "beijing_leave_s": s["beijing_leave_s"],
        "beijing_leave_hms": _fmt_hms(s["beijing_leave_s"]),
        "osd_leave_s": s["osd_leave_s"],
        "osd_leave_hms": _fmt_hms(s["osd_leave_s"]),
        "retract_leave_t": s["retract_leave_t"],
        "glitch_start_f": s["glitch_start_f"],
    }


def note_content(s: dict[str, Any]) -> str:
    if s["offset_dir"] == "fast":
        dir_desc = f"快了 {s['offset_min']} 分 {s['offset_sec_part']} 秒（换算真实北京时间需在监控 OSD 时间基础上减去该偏差）"
    else:
        dir_desc = f"慢了 {s['offset_min']} 分 {s['offset_sec_part']} 秒（换算真实北京时间需在监控 OSD 时间基础上加上该偏差）"

    lines = [
        "东区仓库 3 号分拣监控 · 值班交接说明",
        "======================================",
        f"值班日期：{s['date_str']}",
        "监控点位：CAM-03（东区仓库分拣台俯拍）",
        "",
        "一、作业流程说明",
        "1. 包裹从画面左侧进入“扫码贴标台”，会短暂停留以便扫码识别顶面编号（两位字母+数字）。",
        "2. 随后包裹通过中间“封箱覆膜区”，机器会将包裹翻面并缠绕统一牛皮纸胶带；出隧道后所有包裹外观完全一致，无任何文字标记。",
        "3. 右侧自上而下依次为 A区、B区、C区 三个正式货架；底部为“退件通道”（未入库或退回的包裹会从底部移出画面）。",
        "4. 仅包裹完全进入并停放在货架边框内才算入库；在货架外侧通道短暂路过或停留不算入库。",
        "",
        "二、监控时钟与信号异常提醒（务必注意！）",
        f"1. 3号摄像头未同步 NTP，画面右上角 OSD 叠加时钟目前比真实北京时间{dir_desc}。",
        "2. 线路偶发约 0.8 秒短暂花屏/雪花干扰（信号中断期间操作员仍沿原方向匀速直线推车，恢复后可衔接轨迹）。",
        "",
        "交接人：周明轩（东区仓储主管）",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- Rendering

def _make_blank_box() -> Image.Image:
    im = Image.new("RGB", (BOX_W, BOX_H), (180, 123, 68))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, BOX_W - 1, BOX_H - 1], outline=(110, 68, 32), width=2)
    # Vertical kraft packing tape strip down center
    d.rectangle([BOX_W // 2 - 4, 2, BOX_W // 2 + 4, BOX_H - 3], fill=(214, 166, 110))
    d.line([(BOX_W // 2, 2), (BOX_W // 2, BOX_H - 3)], fill=(158, 108, 58), width=1)
    return im


def _make_labeled_box(code: str, font_mono) -> Image.Image:
    im = Image.new("RGB", (BOX_W, BOX_H), (180, 123, 68))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, BOX_W - 1, BOX_H - 1], outline=(110, 68, 32), width=2)
    # Crisp white top label with bold black 2-char code
    d.rectangle([4, 4, BOX_W - 5, BOX_H - 5], fill=(255, 255, 255), outline=(71, 85, 105), width=1)
    bb = font_mono.getbbox(code)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    tx = (BOX_W - tw) // 2 - bb[0]
    ty = (BOX_H - th) // 2 - bb[1]
    d.text((tx, ty), code, fill=(15, 23, 42), font=font_mono)
    return im


def _make_tunnel_roof(fonts: dict) -> Image.Image:
    tw = TUNNEL_BOX[2] - TUNNEL_BOX[0]
    th = TUNNEL_BOX[3] - TUNNEL_BOX[1]
    im = Image.new("RGB", (tw, th), (51, 65, 85))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, tw - 1, th - 1], outline=(30, 41, 59), width=2)
    # Top and bottom yellow/dark hazard stripes
    for sx in range(0, tw, 12):
        d.rectangle([sx, 2, min(tw - 2, sx + 6), 10], fill=(234, 179, 8))
        d.rectangle([sx, th - 11, min(tw - 2, sx + 6), th - 3], fill=(234, 179, 8))
    # Subtle conveyor rollers lines
    for ly in range(28, th - 20, 36):
        d.line([(6, ly), (tw - 7, ly)], fill=(71, 85, 105), width=1)
    # Vertical Chinese label
    for idx, ch in enumerate("封箱覆膜区"):
        d.text((tw // 2 - 9, 96 + idx * 38), ch, fill=(241, 245, 249), font=fonts["cn_20"])
    return im


def _make_glitch_frames(seed: int, count: int, fonts: dict) -> list[Image.Image]:
    r = rng(seed, "F02_glitch")
    out: list[Image.Image] = []
    # Build fast blocky static noise at 1/4 res and nearest-upscale for realistic CCTV snow
    sw, sh = W // 4, H // 4
    for k in range(count):
        vals = bytes(r.randrange(18, 225) for _ in range(sw * sh))
        gray = Image.frombytes("L", (sw, sh), vals).resize((W, H), Image.NEAREST)
        rgb = Image.merge("RGB", (gray, gray, gray))
        d = ImageDraw.Draw(rgb)
        # Horizontal sync tear bands
        for _ in range(6):
            by = r.randint(40, H - 30)
            bh = r.randint(4, 18)
            col = (20, 24, 30) if r.random() < 0.6 else (210, 220, 230)
            d.rectangle([0, by, W, by + bh], fill=col)
        # OSD banner flicker
        d.rectangle([280, 200, 574, 276], fill=(15, 23, 42), outline=(226, 232, 240), width=2)
        d.text((322, 214), "NO SIGNAL / 信号中断", fill=(248, 250, 252), font=fonts["cn_20"])
        d.text((342, 246), f"CAM-03 RETRYING ({k + 1:02d})", fill=(148, 163, 184), font=fonts["mono_16"])
        out.append(rgb)
    return out


class _Renderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.fonts = load_fonts()
        self.base_bg = self._build_base_bg()
        self.tunnel_roof = _make_tunnel_roof(self.fonts)
        self.blank_box = _make_blank_box()
        self.labeled_boxes = {
            tr["id"]: _make_labeled_box(tr["id"], self.fonts["mono_22"])
            for tr in s["tracks"]
        }
        self.glitch_imgs = _make_glitch_frames(
            s["seed"], s["glitch_end_f"] - s["glitch_start_f"], self.fonts
        )
        self._osd_cache: dict[int, Image.Image] = {}

    def _build_base_bg(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (203, 213, 225))
        d = ImageDraw.Draw(img)

        # Concrete tile grid lines
        for gx in range(0, W, 32):
            d.line([(gx, OSD_H), (gx, H)], fill=(188, 200, 214), width=1)
        for gy in range(OSD_H, H, 32):
            d.line([(0, gy), (W, gy)], fill=(188, 200, 214), width=1)

        # Top OSD bar background
        d.rectangle([0, 0, W, OSD_H], fill=(17, 24, 39))

        # Left Scan Zone (扫码贴标台)
        d.rectangle(SCAN_BOX, fill=(220, 231, 243), outline=(71, 85, 105), width=2)
        d.text((40, 58), "扫码贴标台", fill=(30, 41, 59), font=self.fonts["cn_16"])

        # Central Sorting Bay faint lane guides
        d.rectangle([262, 52, 662, 424], outline=(148, 163, 184), width=1)
        d.text((414, 58), "分拣作业通道", fill=(71, 85, 105), font=self.fonts["cn_16"])

        # Right Shelves: A区, B区, C区
        shelf_styles = {
            "A": ((220, 252, 231), (21, 128, 61)),
            "B": ((219, 234, 254), (29, 78, 216)),
            "C": ((243, 232, 255), (126, 34, 206)),
        }
        for name, box in SHELVES.items():
            fill_c, edge_c = shelf_styles[name]
            d.rectangle(box, fill=fill_c, outline=edge_c, width=3)
            d.text((box[0] + 10, box[1] + 6), f"{name}区货架", fill=edge_c, font=self.fonts["cn_16"])

        # Bottom Exit Lane (退件通道 — cool slate/teal so zero brown pixels)
        d.rectangle(EXIT_BOX, fill=(203, 224, 232), outline=(15, 118, 110), width=2)
        d.text((482, 444), "↓ 退件通道", fill=(15, 118, 110), font=self.fonts["cn_16"])

        return img

    def _get_osd_bar(self, sec_idx: int) -> Image.Image:
        cached = self._osd_cache.get(sec_idx)
        if cached is not None:
            return cached
        bar = Image.new("RGB", (W, OSD_H), (17, 24, 39))
        d = ImageDraw.Draw(bar)
        d.ellipse([14, 11, 24, 21], fill=(239, 68, 68))
        d.text((32, 8), "REC  CAM-03", fill=(248, 250, 252), font=self.fonts["mono_16"])
        d.text((156, 8), "东区仓库分拣台", fill=(203, 213, 225), font=self.fonts["cn_16"])
        hms = _fmt_hms(self.s["osd_start_s"] + sec_idx)
        d.text((596, 6), f"{self.s['date_str']} {hms}", fill=(255, 255, 255), font=self.fonts["mono_20"])
        self._osd_cache[sec_idx] = bar
        return bar

    def render_frame(self, f: int) -> Image.Image:
        gs, ge = self.s["glitch_start_f"], self.s["glitch_end_f"]
        if gs <= f < ge:
            return self.glitch_imgs[f - gs].copy()

        img = self.base_bg.copy()
        t = f / FPS
        # Draw all visible packages (before tunnel roof so packages slide neatly underneath it!)
        for tr in self.s["tracks"]:
            pos = _eval_waypoints(tr["wps"], t)
            if pos is None:
                continue
            cx, cy = pos
            x0 = int(round(cx - BOX_W / 2))
            y0 = int(round(cy - BOX_H / 2))
            if x0 + BOX_W < 0 or x0 >= W or y0 + BOX_H < OSD_H or y0 >= H:
                continue
            sprite = self.labeled_boxes[tr["id"]] if cx < TUNNEL_MID_X else self.blank_box
            img.paste(sprite, (x0, y0))

        # Overlay sealing tunnel roof & top OSD bar
        img.paste(self.tunnel_roof, (TUNNEL_BOX[0], TUNNEL_BOX[1]))
        img.paste(self._get_osd_bar(f // FPS), (0, 0))
        return img


def render_frames(seed: int, frame_indices: list[int]) -> list[Image.Image]:
    s = spec(seed)
    r = _Renderer(s)
    return [r.render_frame(fi) for fi in frame_indices]


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    s = spec(seed)
    write(workdir / NOTE_NAME, note_content(s))

    out_mp4 = workdir / VIDEO_NAME
    renderer = _Renderer(s)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-threads", "1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-x264-params", "threads=1:lookahead_threads=1:sliced_threads=0",
        "-bsf:v", "filter_units=remove_types=6",
        "-fflags", "+bitexact", "-flags:v", "+bitexact",
        "-map_metadata", "-1", "-metadata", "encoder=",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f in range(N_FRAMES):
            proc.stdin.write(renderer.render_frame(f).tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed (rc={rc}): {stderr}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
