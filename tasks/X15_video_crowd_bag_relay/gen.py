"""Generator and constructive ground truth for X15 (video_crowd_bag_relay).

Pure Python 3.10+ stdlib + PIL + ffmpeg. 100% deterministic for any given seed.
"""
from __future__ import annotations

import hashlib
import math
import os
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write

W, H = 800, 520
PAD = 4
FPS = 20
DURATION = 27
N_FRAMES = FPS * DURATION  # 540 frames

VIDEO_NAME = "驿站监控.mp4"
NOTE_NAME = "顾客求助.txt"
DELIVERABLE_NAME = "追踪结果.txt"

# Left pickup shelf
SHELF_BOX = (20, 62, 84, 458)
SHELF_X = 52.0
SHELF_YS = (100.0, 164.0, 228.0, 292.0, 356.0, 420.0)

# Table 1 (中心拆包台) + 70px overhead hanging signboard ("核对单号再离店")
TABLE1_BOX = (240, 140, 412, 380)
TABLE1_CX = 326.0
TABLE1_CY = 260.0
TABLE1_Y_TOP = 168.0
TABLE1_Y_BOT = 352.0
TABLE1_EDGE_TOP = 120.0
TABLE1_EDGE_BOT = 400.0
SIGN_BOX = (228, 225, 424, 295)  # 196 x 70 px hanging strip occluding middle of Table 1

# Bench 2 (打包台2) & Bench 3 (打包台3)
BENCH2_BOX = (536, 102, 604, 208)
BENCH3_BOX = (536, 312, 604, 418)
BENCH_CX = 570.0
BENCH_LEFT_X = 514.0
BENCH_RIGHT_X = 626.0
BENCH2_SLOTS = (128.0, 182.0)
BENCH3_SLOTS = (338.0, 392.0)

# Right wall exits 1号口..6号口
EXIT_NAMES = ("1号口", "2号口", "3号口", "4号口", "5号口", "6号口")
EXIT_YS = (72.0, 146.0, 220.0, 294.0, 368.0, 442.0)
EXIT_DOOR_X = 766.0

# 4 parameterized reveal items (purely visual colored icons inside box during t=0.45..1.35s)
ITEMS = (
    ("red_headphones", "红色耳机", "一副红色头戴式耳机"),
    ("blue_thermos", "蓝色保温杯", "一个蓝色保温杯"),
    ("green_camera", "绿色相机", "一台绿色便携相机"),
    ("yellow_umbrella", "黄色折伞", "一把黄色折叠伞"),
)

# Overlapping muted everyday jacket colors (NO neon colors! Multiple customers share exact same color!)
# Carefully kept low (R - B <= 28) so tan kraft cardboard boxes (R - B ~ 115) remain crisp & distinct.
JACKET_PALETTE = (
    ((74, 78, 86), (48, 52, 58)),     # 0: charcoal gray
    ((52, 66, 94), (34, 44, 66)),     # 1: dark navy
    ((80, 94, 76), (54, 66, 52)),     # 2: muted olive
    ((90, 104, 118), (62, 74, 86)),   # 3: slate blue-gray
    ((94, 74, 68), (64, 48, 44)),     # 4: warm dark cocoa-brown
)

STAFF_JACKET = ((56, 118, 122), (38, 82, 86))  # Distinct muted teal-gray station vest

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


def _pick_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont:
    for p in candidates:
        if os.path.isfile(p):
            key = (p, size)
            if key not in _FONT_CACHE:
                _FONT_CACHE[key] = ImageFont.truetype(p, size)
            return _FONT_CACHE[key]
    raise RuntimeError(f"No suitable font found in {candidates[:3]}")


def load_fonts() -> dict[str, ImageFont.FreeTypeFont]:
    return {
        "cn_11": _pick_font(CN_FONT_CANDIDATES, 11),
        "cn_12": _pick_font(CN_FONT_CANDIDATES, 12),
        "cn_13": _pick_font(CN_FONT_CANDIDATES, 13),
        "cn_14": _pick_font(CN_FONT_CANDIDATES, 14),
        "cn_18": _pick_font(CN_FONT_CANDIDATES, 18),
        "mono_13": _pick_font(MONO_FONT_CANDIDATES, 13),
    }


# ---------------------------------------------------------------- Smooth 2D curve primitives

def _norm2(vx: float, vy: float) -> tuple[float, float]:
    m = math.hypot(vx, vy)
    if m < 1e-6:
        return (1.0, 0.0)
    return (vx / m, vy / m)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _seg_eval(seg: tuple, t: float) -> tuple[float, float, float, float]:
    """Evaluate a segment (t0, t1, p0, pc, p1) -> (x, y, vx, vy)."""
    t0, t1, p0, pc, p1 = seg
    dt = t1 - t0
    if dt <= 1e-9:
        return (p1[0], p1[1], 0.0, 0.0)
    u = _clamp((t - t0) / dt, 0.0, 1.0)
    if pc is None:
        x = p0[0] + (p1[0] - p0[0]) * u
        y = p0[1] + (p1[1] - p0[1]) * u
        vx = (p1[0] - p0[0]) / dt
        vy = (p1[1] - p0[1]) / dt
        return (x, y, vx, vy)
    omu = 1.0 - u
    x = omu * omu * p0[0] + 2.0 * omu * u * pc[0] + u * u * p1[0]
    y = omu * omu * p0[1] + 2.0 * omu * u * pc[1] + u * u * p1[1]
    vx = (2.0 * omu * (pc[0] - p0[0]) + 2.0 * u * (p1[0] - pc[0])) / dt
    vy = (2.0 * omu * (pc[1] - p0[1]) + 2.0 * u * (p1[1] - pc[1])) / dt
    return (x, y, vx, vy)


def _eval_segs(segs: list[tuple], t: float) -> tuple[float, float, float, float] | None:
    if not segs or t < segs[0][0] - 1e-6 or t > segs[-1][1] + 1e-6:
        return None
    for s in segs:
        if s[0] - 1e-6 <= t <= s[1] + 1e-6:
            return _seg_eval(s, t)
    return _seg_eval(segs[-1], segs[-1][1])


def _lin(t0: float, t1: float, p0: tuple[float, float], p1: tuple[float, float]) -> tuple:
    return (t0, t1, p0, None, p1)


def _hold(t0: float, t1: float, p: tuple[float, float]) -> tuple:
    return (t0, t1, p, None, p)


def _bez(t0: float, t1: float, p0: tuple[float, float], p1: tuple[float, float], bulge: float = 0.0) -> tuple:
    if abs(bulge) < 1e-6:
        return (t0, t1, p0, None, p1)
    mx = 0.5 * (p0[0] + p1[0])
    my = 0.5 * (p0[1] + p1[1])
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    px, py = _norm2(-dy, dx)
    pc = (mx + bulge * px, my + bulge * py)
    return (t0, t1, p0, pc, p1)


def _chain_waypoints(
    t0: float,
    t1: float,
    pts: list[tuple[float, float]],
    bulges: list[float] | None = None,
) -> list[tuple]:
    """Chain waypoints across [t0, t1] proportional to segment lengths with gentle curves."""
    n = len(pts) - 1
    if n <= 0:
        return [_hold(t0, t1, pts[0])]
    lens = [max(1.0, math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])) for i in range(n)]
    tot = sum(lens)
    segs: list[tuple] = []
    cur = t0
    for i in range(n):
        nxt = t1 if i == n - 1 else cur + (t1 - t0) * (lens[i] / tot)
        b = bulges[i] if bulges and i < len(bulges) else 0.0
        segs.append(_bez(cur, nxt, pts[i], pts[i + 1], b))
        cur = nxt
    return segs


def _make_leg_with_const_window(
    t_start: float,
    t_end: float,
    p_start: tuple[float, float],
    p_end: tuple[float, float],
    t_mid: float,
    p_mid: tuple[float, float],
    v_mid: tuple[float, float],
    half_win: float = 0.50,
) -> list[tuple]:
    """Build smooth curved leg with an exact constant-velocity window [t_mid-half_win, t_mid+half_win]."""
    ta = t_mid - half_win
    tb = t_mid + half_win
    pa = (p_mid[0] - v_mid[0] * half_win, p_mid[1] - v_mid[1] * half_win)
    pb = (p_mid[0] + v_mid[0] * half_win, p_mid[1] + v_mid[1] * half_win)
    dt1 = max(0.15, ta - t_start)
    dt3 = max(0.15, t_end - tb)
    vspd = max(1.0, math.hypot(v_mid[0], v_mid[1]))
    # Cap tangent pull so the quadratic Bezier never loops backwards behind p_start or past p_end!
    d1 = math.hypot(pa[0] - p_start[0], pa[1] - p_start[1])
    d3 = math.hypot(p_end[0] - pb[0], p_end[1] - pb[1])
    k1 = min(0.5 * dt1, 0.72 * d1 / vspd)
    k3 = min(0.5 * dt3, 0.72 * d3 / vspd)
    pc1 = (
        _clamp(pa[0] - v_mid[0] * k1, 45.0, W - 45.0),
        _clamp(pa[1] - v_mid[1] * k1, 32.0, H - 32.0),
    )
    pc3 = (
        _clamp(pb[0] + v_mid[0] * k3, 45.0, W - 45.0),
        _clamp(pb[1] + v_mid[1] * k3, 32.0, H - 32.0),
    )
    return [
        (t_start, ta, p_start, pc1, pa),
        (ta, tb, pa, None, pb),
        (tb, t_end, pb, pc3, p_end),
    ]


# ---------------------------------------------------------------- Obstacle & routing helpers

def _in_rect(x: float, y: float, rect: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return (rect[0] - pad) <= x <= (rect[2] + pad) and (rect[1] - pad) <= y <= (rect[3] + pad)


def _hits_furniture(x: float, y: float, pad: float = 13.0) -> bool:
    """Check if a walking person/box hits solid interior of Shelf, Table 1, Bench 2, or Bench 3."""
    if _in_rect(x, y, SHELF_BOX, pad * 0.6):
        return True
    if _in_rect(x, y, TABLE1_BOX, pad):
        return True
    if _in_rect(x, y, BENCH2_BOX, pad):
        return True
    if _in_rect(x, y, BENCH3_BOX, pad):
        return True
    return False


def _route_table1_to_exit(
    p_start: tuple[float, float],
    exit_idx: int,
    side_sign: int,
) -> list[tuple[float, float]]:
    """Safe obstacle-free waypoints from Table 1 top/bottom outer corridor to a right-wall exit."""
    ey = EXIT_YS[exit_idx]
    ex_door = (EXIT_DOOR_X, ey)
    ex_out = (W + 34.0, ey)
    # Top aisle: y=62, Mid aisle: y=260, Bot aisle: y=458
    if ey <= 110.0:
        lane_y = 62.0
    elif ey >= 410.0:
        lane_y = 458.0
    elif side_sign < 0 and ey <= 240.0:
        lane_y = 62.0
    elif side_sign > 0 and ey >= 280.0:
        lane_y = 458.0
    else:
        lane_y = 260.0

    edge_y = 92.0 if side_sign < 0 else 428.0
    pts = [p_start, (448.0, edge_y)]
    if abs(edge_y - lane_y) > 40.0:
        pts.append((468.0, lane_y))
    pts.append((650.0, lane_y))
    if abs(lane_y - ey) > 35.0:
        pts.append((692.0, ey))
    pts.append(ex_door)
    pts.append(ex_out)
    return pts


def _route_bench_left_to_exit(
    p_start: tuple[float, float],
    bench_id: int,
    exit_idx: int,
    force_outer: bool = False,
) -> list[tuple[float, float]]:
    """Safe obstacle-free waypoints from left edge of Bench 2 or 3 (x~504) to an exit."""
    ey = EXIT_YS[exit_idx]
    ex_door = (EXIT_DOOR_X, ey)
    ex_out = (W + 34.0, ey)
    if force_outer:
        lane_y = 62.0 if bench_id == 2 else 458.0
    elif bench_id == 2:
        if ey <= 185.0:
            lane_y = 62.0
        elif ey >= 415.0:
            lane_y = 458.0
        else:
            lane_y = 260.0
    else:
        if ey >= 335.0:
            lane_y = 458.0
        elif ey <= 105.0:
            lane_y = 62.0
        else:
            lane_y = 260.0
    pts = [p_start, (470.0, lane_y), (648.0, lane_y)]
    if abs(lane_y - ey) > 35.0:
        pts.append((702.0, ey))
    pts.append(ex_door)
    pts.append(ex_out)
    return pts


# ---------------------------------------------------------------- Person/Box coupled model

class _PersonTrack:
    """Evaluates person position (px, py) and facing (ux, uy) from explicit segments or carried box."""

    def __init__(self, cid: str, color_idx: int, is_staff: bool = False) -> None:
        self.cid = cid
        self.color_idx = color_idx
        self.is_staff = is_staff
        # List of entries: (t0, t1, kind, payload)
        # kind == "free": payload = (segs, fixed_facing_or_None)
        # kind == "carry": payload = (box_segs, offset_dist)
        self.entries: list[tuple[float, float, str, Any]] = []

    def add_free(
        self,
        segs: list[tuple],
        fixed_facing: tuple[float, float] | None = None,
    ) -> None:
        if not segs:
            return
        self.entries.append((segs[0][0], segs[-1][1], "free", (segs, fixed_facing)))

    def add_carry(self, t0: float, t1: float, box_segs: list[tuple], offset: float = 18.0) -> None:
        self.entries.append((t0, t1, "carry", (box_segs, offset)))

    def eval(self, t: float) -> tuple[float, float, float, float] | None:
        for t0, t1, kind, payload in self.entries:
            if t0 - 1e-6 <= t <= t1 + 1e-6:
                if kind == "free":
                    segs, fixed = payload
                    v = _eval_segs(segs, t)
                    if v is None:
                        return None
                    x, y, vx, vy = v
                    if fixed is not None:
                        ux, uy = fixed
                    elif math.hypot(vx, vy) > 4.0:
                        ux, uy = _norm2(vx, vy)
                    else:
                        ux, uy = (1.0, 0.0)
                    return (x, y, ux, uy)
                else:
                    box_segs, offset = payload
                    v = _eval_segs(box_segs, t)
                    if v is None:
                        return None
                    bx, by, vx, vy = v
                    # Smoothly estimate facing even right near segment endpoints
                    if math.hypot(vx, vy) < 6.0:
                        v2 = _eval_segs(box_segs, min(t1, t + 0.08))
                        if v2 is not None and math.hypot(v2[2], v2[3]) >= 6.0:
                            vx, vy = v2[2], v2[3]
                        else:
                            v3 = _eval_segs(box_segs, max(t0, t - 0.08))
                            if v3 is not None and math.hypot(v3[2], v3[3]) >= 6.0:
                                vx, vy = v3[2], v3[3]
                    ux, uy = _norm2(vx, vy)
                    return (bx - offset * ux, by - offset * uy, ux, uy)
        return None


# ---------------------------------------------------------------- Scenario builder (spec)

def _plaza_x_band(x: float) -> tuple[float, float]:
    """Return obstacle-free horizontal band [lo, hi] for Left, Middle, or Right vertical plaza."""
    if x < 240.0:
        return (112.0, 206.0)
    if x < 536.0:
        return (438.0, 510.0)
    return (628.0, 728.0)


def _build_crossing_partner(
    cid: str,
    color_idx: int,
    t_cross: float,
    p_target: tuple[float, float],
    v_target: tuple[float, float],
    r_local,
    existing_box_segs: list[list[tuple]],
    preferred_exit_idx: int | None = None,
    avoid_exits: set[int] | None = None,
    shelf_slot: int | None = None,
    t_shelf_pick: float | None = None,
) -> tuple[list[tuple], _PersonTrack, int | None] | None:
    """Construct a natural curved crossing customer whose box merges with Target Box for 0.20..0.40s."""
    avoid = avoid_exits or set()
    tx, ty = p_target
    tvx, tvy = v_target
    utx, uty = _norm2(tvx, tvy)
    band_lo, band_hi = _plaza_x_band(tx)

    # Candidate directions: both vertical-plaza-aligned AND rotated relative to v_target!
    cand_dirs: list[tuple[float, float]] = []
    # 1) Nearly vertical plaza-aligned directions (never hit flanking furniture!)
    vert_dirs = [
        (0.0, 1.0), (0.0, -1.0),
        (0.18, 0.984), (-0.18, 0.984),
        (0.18, -0.984), (-0.18, -0.984),
        (0.32, 0.947), (-0.32, 0.947),
        (0.32, -0.947), (-0.32, -0.947),
    ]
    r_local.shuffle(vert_dirs)
    cand_dirs.extend(vert_dirs)

    # 2) Rotated angles relative to v_target
    angles = [84.0, -84.0, 72.0, -72.0, 102.0, -102.0, 60.0, -60.0, 116.0, -116.0]
    r_local.shuffle(angles)
    for ang_deg in angles:
        rad = math.radians(ang_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        cand_dirs.append((utx * ca - uty * sa, utx * sa + uty * ca))

    d_signs = [1.0, -1.0]
    r_local.shuffle(d_signs)
    speeds = [104.0, 114.0, 94.0]

    for ux, uy in cand_dirs:
        # Enforce crisp non-parallel crossing angle [38 deg .. 142 deg]
        dot = _clamp(ux * utx + uy * uty, -1.0, 1.0)
        if abs(dot) > 0.788:  # cos(38 deg)
            continue

        for speed in speeds:
            vx, vy = ux * speed, uy * speed
            rvx, rvy = vx - tvx, vy - tvy
            rspd = math.hypot(rvx, rvy)
            if rspd < 98.0:
                continue
            nx, ny = _norm2(-rvy, rvx)

            for ds in d_signs:
                d_min = r_local.uniform(9.5, 13.0) * ds
                cx = tx + d_min * nx
                cy = ty + d_min * ny

                # Constant-velocity crossing window [t_cross - 0.38, t_cross + 0.38]
                hw = 0.38
                p_pre = (cx - vx * hw, cy - vy * hw)
                p_post = (cx + vx * hw, cy + vy * hw)

                # Check crossing window stays well inside arena & clear of furniture
                ok_win = True
                for k in range(11):
                    tk = (t_cross - hw) + k * (2.0 * hw / 10.0)
                    xk = cx + vx * (tk - t_cross)
                    yk = cy + vy * (tk - t_cross)
                    if not (98.0 <= xk <= 738.0 and 28.0 <= yk <= 492.0):
                        ok_win = False
                        break
                    if _hits_furniture(xk, yk, pad=16.0):
                        ok_win = False
                        break
                    pxk, pyk = xk - 18.0 * ux, yk - 18.0 * uy
                    if not (94.0 <= pxk <= 748.0 and 20.0 <= pyk <= 500.0) or _hits_furniture(pxk, pyk, pad=13.0):
                        ok_win = False
                        break
                if not ok_win:
                    continue

                t_win_a = t_cross - hw
                t_win_b = t_cross + hw

                # Try 3 small lane offsets for pre/post entry/exit to weave cleanly past other boxes
                for lane_shift in (0.0, -18.0, 18.0):
                    # Build obstacle-safe pre_segs (backward from p_pre to shelf or top/bottom intake doorway)
                    if shelf_slot is not None and t_shelf_pick is not None and t_shelf_pick < t_win_a - 0.9:
                        sy = SHELF_YS[shelf_slot]
                        p_start = (102.0, sy)
                        t_pre_seg = [
                            _hold(0.0, t_shelf_pick - 0.15, (SHELF_X, sy)),
                            _lin(t_shelf_pick - 0.15, t_shelf_pick + 0.15, (SHELF_X, sy), (82.0, sy)),
                            _lin(t_shelf_pick + 0.15, t_shelf_pick + 0.35, (82.0, sy), p_start),
                        ]
                        t_start_walk = t_shelf_pick + 0.35
                        dt1 = t_win_a - t_start_walk
                        pc1 = (
                            _clamp(p_pre[0] - 0.45 * vx * dt1 + lane_shift, band_lo, band_hi),
                            _clamp(p_pre[1] - 0.45 * vy * dt1, 34.0, H - 34.0),
                        )
                        pre_segs = t_pre_seg + [(t_start_walk, t_win_a, p_start, pc1, p_pre)]
                        use_shelf = True
                    else:
                        use_shelf = False
                        ty_wall = -26.0 if vy >= 0.0 else H + 26.0
                        if abs(vy) > 25.0:
                            dtb = (p_pre[1] - ty_wall) / vy
                            if 0.65 <= dtb <= 4.4:
                                ex = _clamp(p_pre[0] - vx * dtb + lane_shift, band_lo, band_hi)
                            else:
                                ex = _clamp(p_pre[0] - 0.35 * vx + lane_shift, band_lo, band_hi)
                                dtb = max(0.95, math.hypot(p_pre[0] - ex, p_pre[1] - ty_wall) / 100.0)
                        else:
                            ex = _clamp(p_pre[0] - 0.35 * vx + lane_shift, band_lo, band_hi)
                            dtb = max(0.95, math.hypot(p_pre[0] - ex, p_pre[1] - ty_wall) / 100.0)
                        entry_pt = (ex, ty_wall)
                        t_enter = max(0.05, t_win_a - dtb)
                        dt1 = t_win_a - t_enter
                        pc1 = (
                            _clamp(p_pre[0] - 0.42 * vx * dt1, band_lo, band_hi),
                            _clamp(p_pre[1] - 0.42 * vy * dt1, 28.0, H - 28.0),
                        )
                        pre_segs = [(t_enter, t_win_a, entry_pt, pc1, p_pre)]

                    # Build obstacle-safe post_segs (forward from p_post to exit or top/bottom wall)
                    chosen_exit: int | None = None
                    if preferred_exit_idx is not None:
                        chosen_exit = preferred_exit_idx
                        ey = EXIT_YS[chosen_exit]
                        dist_ex = math.hypot(EXIT_DOOR_X - p_post[0], ey - p_post[1])
                        dt_ex = max(0.85, dist_ex / 104.0)
                        t_door = min(DURATION - 0.35, t_win_b + dt_ex)
                        dt_ex = t_door - t_win_b
                        if dt_ex < 0.65:
                            continue
                        pc3 = (
                            _clamp(p_post[0] + 0.42 * vx * dt_ex + 0.5 * lane_shift, 626.0, 744.0),
                            _clamp(p_post[1] + 0.42 * vy * dt_ex, 30.0, H - 30.0),
                        )
                        post_segs = [
                            (t_win_b, t_door, p_post, pc3, (EXIT_DOOR_X, ey)),
                            _lin(t_door, min(DURATION + 0.8, t_door + 0.55), (EXIT_DOOR_X, ey), (W + 34.0, ey)),
                        ]
                    else:
                        ty_wall = H + 28.0 if vy >= 0.0 else -28.0
                        if abs(vy) > 25.0:
                            dtf = (ty_wall - p_post[1]) / vy
                            if 0.65 <= dtf <= 4.5:
                                fx = _clamp(p_post[0] + vx * dtf - lane_shift, band_lo, band_hi)
                            else:
                                fx = _clamp(p_post[0] + 0.35 * vx - lane_shift, band_lo, band_hi)
                                dtf = max(0.95, math.hypot(fx - p_post[0], ty_wall - p_post[1]) / 100.0)
                        else:
                            fx = _clamp(p_post[0] + 0.35 * vx - lane_shift, band_lo, band_hi)
                            dtf = max(0.95, math.hypot(fx - p_post[0], ty_wall - p_post[1]) / 100.0)
                        exit_pt = (fx, ty_wall)
                        t_leave = t_win_b + dtf
                        dt3 = t_leave - t_win_b
                        pc3 = (
                            _clamp(p_post[0] + 0.42 * vx * dt3, band_lo, band_hi),
                            _clamp(p_post[1] + 0.42 * vy * dt3, 28.0, H - 28.0),
                        )
                        post_segs = [(t_win_b, t_leave, p_post, pc3, exit_pt)]

                    full_box_segs = pre_segs + [(t_win_a, t_win_b, p_pre, None, p_post)] + post_segs

                    # Validate full trajectory: zero furniture hits & zero bad collisions with other boxes!
                    valid = True
                    t_scan0 = full_box_segs[0][0]
                    t_scan1 = min(float(DURATION), full_box_segs[-1][1])
                    f0 = max(0, int(math.ceil(t_scan0 * FPS)))
                    f1 = min(N_FRAMES - 1, int(math.floor(t_scan1 * FPS)))
                    for f in range(f0, f1 + 1):
                        tf = f / FPS
                        ev = _eval_segs(full_box_segs, tf)
                        if ev is None:
                            continue
                        bx, by, bvx, bvy = ev
                        if not (0.0 <= bx <= W and 0.0 <= by <= H):
                            continue
                        if use_shelf and tf < t_shelf_pick + 0.30:
                            pass
                        else:
                            if _hits_furniture(bx, by, pad=15.0):
                                valid = False
                                break
                            bux, buy = _norm2(bvx, bvy)
                            if math.hypot(bvx, bvy) > 5.0 and _hits_furniture(bx - 18.0 * bux, by - 18.0 * buy, pad=12.0):
                                valid = False
                                break

                        for b_idx, ob in enumerate(existing_box_segs):
                            oev = _eval_segs(ob, tf)
                            if oev is None:
                                continue
                            ox, oy = oev[0], oev[1]
                            if not (0.0 <= ox <= W and 0.0 <= oy <= H):
                                continue
                            dist = math.hypot(bx - ox, by - oy)
                            if b_idx == 0 and abs(tf - t_cross) <= 0.65:
                                continue
                            min_req = 46.0 if b_idx == 0 else 40.0
                            if dist < min_req:
                                valid = False
                                break
                        if not valid:
                            break

                    if not valid:
                        continue

                    # Build coupled PersonTrack
                    pt = _PersonTrack(cid, color_idx)
                    if use_shelf:
                        sy = SHELF_YS[shelf_slot]
                        start_y = -22.0 if sy < 260.0 else H + 22.0
                        t_app = max(0.1, t_shelf_pick - 1.45)
                        pt.add_free(_chain_waypoints(t_app, t_shelf_pick - 0.15, [(118.0, start_y), (100.0, sy)]))
                        pt.add_free([_hold(t_shelf_pick - 0.15, t_shelf_pick + 0.15, (100.0, sy))], fixed_facing=(-1.0, 0.0))
                        pt.add_free([_lin(t_shelf_pick + 0.15, t_shelf_pick + 0.35, (100.0, sy), (82.0, sy))], fixed_facing=(1.0, 0.0))
                        pt.add_carry(t_shelf_pick + 0.35, full_box_segs[-1][1], full_box_segs, offset=18.0)
                    else:
                        pt.add_carry(full_box_segs[0][0], full_box_segs[-1][1], full_box_segs, offset=18.0)
                    return full_box_segs, pt, chosen_exit

    return None


def _spec_try(seed: int, attempt: int) -> dict[str, Any]:
    r = rng(seed, f"X15_spec_v1_{attempt}")

    # Vary carrier count across seeds: seed%3 == 0 -> 3, == 1 -> 4, == 2 -> 2
    n_carriers = (3, 4, 2)[seed % 3]
    item_key, item_short, item_desc = ITEMS[r.randrange(len(ITEMS))]

    # Target shelf slot (0..5)
    target_slot = r.randrange(6)
    other_slots = [i for i in range(6) if i != target_slot]
    r.shuffle(other_slots)
    slot_B = other_slots[0]
    slot_E = other_slots[1]
    slot_H = other_slots[2]
    slot_I = other_slots[3]
    slot_J = other_slots[4]

    # Table 1 orientation: +1 = A at TOP -> Target slides DOWN to B; -1 = A at BOTTOM -> Target slides UP to B
    t1_dir = r.choice([1, -1])
    t1_dx = r.choice([1, -1])

    y_row_A = TABLE1_Y_TOP if t1_dir == 1 else TABLE1_Y_BOT
    y_row_B = TABLE1_Y_BOT if t1_dir == 1 else TABLE1_Y_TOP
    y_edge_A = TABLE1_EDGE_TOP if t1_dir == 1 else TABLE1_EDGE_BOT
    y_edge_B = TABLE1_EDGE_BOT if t1_dir == 1 else TABLE1_EDGE_TOP
    y_out_A = 102.0 if t1_dir == 1 else 418.0
    y_out_B = 418.0 if t1_dir == 1 else 102.0

    # Horizontal x coordinates on Table 1 (mirrored around TABLE1_CX = 326 when t1_dx == -1)
    def mx(x_pos: float) -> float:
        return TABLE1_CX + t1_dx * (x_pos - TABLE1_CX)

    x_T0, x_T1 = mx(300.0), mx(356.0)      # Target slides diagonally under 70px hanging sign!
    x_D2_0, x_D2_1 = mx(368.0), mx(292.0)  # Decoy 2 slides opposite diagonal (X-crossing!)
    x_D1_0, x_D1_1 = mx(398.0), mx(330.0)  # Decoy 1 slides reverse direction (B -> A)
    x_D3 = mx(254.0)                       # Decoy 3 sits on side A of Table 1 (>=46px from x_T0)

    # Exits (strictly distinct!)
    exits_perm = list(range(6))
    r.shuffle(exits_perm)
    witness_exit_idx = exits_perm[0]  # Customer A's exit (with Decoy 1)
    final_exit_idx = exits_perm[1]    # True final exit of Target Box!
    exit_B_idx = exits_perm[2]        # Customer B's decoy exit (when N >= 3)
    exit_C_idx = exits_perm[3]        # Customer C's decoy exit (when N == 4)
    decoy_cross_exit_idx = exits_perm[4]  # Crossing partner's exit on final leg
    exit_other_idx = exits_perm[5]

    # Bench selection for Swap #2 / Swap #3
    if n_carriers in (3, 4):
        bench_first = r.choice([2, 3])
        bench_second = 5 - bench_first
    else:
        bench_first = 2
        bench_second = 3

    def bench_slots(bid: int) -> tuple[float, float]:
        return BENCH2_SLOTS if bid == 2 else BENCH3_SLOTS

    # Jacket colors: overlapping muted tones, multiple carriers & crossing decoys share EXACT same color!
    col_A = r.randrange(len(JACKET_PALETTE))
    col_B = r.randrange(len(JACKET_PALETTE))
    col_C = col_A if r.random() < 0.5 else r.randrange(len(JACKET_PALETTE))
    col_D = col_B if r.random() < 0.5 else r.randrange(len(JACKET_PALETTE))

    # Timing parameters (exact integer seconds for final swap; lift runs strictly in [t_swap+0.05, t_swap+0.40]!)
    t_reveal_0, t_reveal_1 = 0.45, 1.35
    t_A_pick_shelf = 1.90
    t_A_put_t1 = 5.60
    t_slide_T0, t_slide_T1 = 6.10, 8.10
    t_slide_D2_0, t_slide_D2_1 = 6.60, 8.60
    t_slide_D1_0, t_slide_D1_1 = 7.45, 9.45

    if n_carriers == 2:
        t_swap1 = float(r.choice([10, 11]))
        t_last_swap = t_swap1
        penult_swap_sec = int(round(t_A_pick_shelf))
        penult_exit_idx = witness_exit_idx
    elif n_carriers == 3:
        t_swap1 = 9.0
        t_swap2 = float(r.choice([16, 17, 18]))
        t_last_swap = t_swap2
        penult_swap_sec = int(round(t_swap1))
        penult_exit_idx = exit_B_idx
    else:
        t_swap1 = 9.0
        t_swap2 = 14.0
        t_swap3 = float(r.choice([21, 22]))
        t_last_swap = t_swap3
        penult_swap_sec = int(round(t_swap2))
        penult_exit_idx = exit_C_idx

    # ================================================================
    # 1. TARGET BOX TRAJECTORY + CARRIER PERSON TRACKS (A, B, C, D)
    # ================================================================
    target_box: list[tuple] = []
    people: list[_PersonTrack] = []
    other_boxes: list[dict[str, Any]] = []
    scheduled_crossings: list[tuple[float, tuple[float, float], tuple[float, float], int, int | None]] = []

    # ---- Leg 1: Shelf -> Table 1 (Customer A) ----
    sy_A = SHELF_YS[target_slot]
    target_box.append(_hold(0.0, t_A_pick_shelf - 0.15, (SHELF_X, sy_A)))
    target_box.append(_lin(t_A_pick_shelf - 0.15, t_A_pick_shelf + 0.15, (SHELF_X, sy_A), (82.0, sy_A)))
    target_box.append(_lin(t_A_pick_shelf + 0.15, t_A_pick_shelf + 0.35, (82.0, sy_A), (104.0, sy_A)))

    p_A_walk0 = (104.0, sy_A)
    p_A_corner = (204.0, y_out_A)       # Strictly left & outside Table 1 corner!
    p_A_t1_pre = (x_T0, y_out_A)        # Outer corridor aligned with x_T0 (66px from y_row_A!)
    t_A_walk0 = t_A_pick_shelf + 0.35   # 2.25
    t_A_corner = 4.65
    t_A_walk1 = t_A_put_t1 - 0.35       # 5.25

    # Place Crossing #1 cleanly in Left Open Plaza (x ~ 158)
    t_c1 = 0.5 * (t_A_walk0 + t_A_corner)  # 3.45
    y_c1 = _clamp(0.45 * sy_A + 0.55 * y_out_A + r.uniform(-16.0, 16.0), 86.0, 434.0)
    p_c1 = (158.0, y_c1)
    v1_dir = _norm2(p_A_corner[0] - p_A_walk0[0], p_A_corner[1] - p_A_walk0[1])
    v_c1 = (v1_dir[0] * 92.0, v1_dir[1] * 92.0)

    leg1_segs = _make_leg_with_const_window(
        t_A_walk0, t_A_corner, p_A_walk0, p_A_corner, t_c1, p_c1, v_c1, half_win=0.42
    )
    target_box.extend(leg1_segs)
    # Walk smoothly along outer edge of Table 1 to x_T0, then place straight onto Table 1!
    target_box.append(_lin(t_A_corner, t_A_walk1, p_A_corner, p_A_t1_pre))
    target_box.append(_lin(t_A_walk1, t_A_put_t1, p_A_t1_pre, (x_T0, y_row_A)))
    target_box.append(_hold(t_A_put_t1, t_slide_T0, (x_T0, y_row_A)))
    # Slide across Table 1 beneath 70px hanging sign at exact constant velocity!
    target_box.append(_lin(t_slide_T0, t_slide_T1, (x_T0, y_row_A), (x_T1, y_row_B)))
    target_box.append(_hold(t_slide_T1, t_swap1 + 0.05, (x_T1, y_row_B)))
    # Customer B lifts Target Box strictly inside integer second t_swap1!
    p_B_lift = (x_T1, y_out_B)
    p_B_clear = (438.0, y_out_B)
    t_b_lift_end = t_swap1 + 0.40
    t_b_clear = t_b_lift_end + 0.60
    target_box.append(_lin(t_swap1 + 0.05, t_b_lift_end, (x_T1, y_row_B), p_B_lift))
    target_box.append(_lin(t_b_lift_end, t_b_clear, p_B_lift, p_B_clear))

    scheduled_crossings.append((t_c1, p_c1, v_c1, col_A, None))

    # Build Decoy Box 1 (carried by B from shelf EARLY -> Table 1 -> slides to side A -> picked up by A -> witness_exit!)
    sy_B = SHELF_YS[slot_B]
    t_B_pick_shelf = 0.60
    t_B_put_t1 = 4.45
    t_A_pick_d1 = 10.00
    p_B_t1_pre = (x_D1_0, y_out_B)
    p_A_d1_lift = (x_D1_1, y_out_A)

    mid_B_y = 454.0 if t1_dir == 1 else 66.0
    d1_box: list[tuple] = [
        _hold(0.0, t_B_pick_shelf - 0.15, (SHELF_X, sy_B)),
        _lin(t_B_pick_shelf - 0.15, t_B_pick_shelf + 0.15, (SHELF_X, sy_B), (82.0, sy_B)),
        _lin(t_B_pick_shelf + 0.15, t_B_pick_shelf + 0.35, (82.0, sy_B), (108.0, sy_B)),
    ]
    d1_box.extend(_chain_waypoints(
        t_B_pick_shelf + 0.35, t_B_put_t1 - 0.35,
        [(108.0, sy_B), (176.0, mid_B_y), (x_D1_0, mid_B_y), p_B_t1_pre],
        bulges=[8.0 * t1_dir, 0.0, 0.0],
    ))
    d1_box.append(_lin(t_B_put_t1 - 0.35, t_B_put_t1, p_B_t1_pre, (x_D1_0, y_row_B)))
    d1_box.append(_hold(t_B_put_t1, t_slide_D1_0, (x_D1_0, y_row_B)))
    d1_box.append(_lin(t_slide_D1_0, t_slide_D1_1, (x_D1_0, y_row_B), (x_D1_1, y_row_A)))
    d1_box.append(_hold(t_slide_D1_1, t_A_pick_d1 + 0.05, (x_D1_1, y_row_A)))
    d1_box.append(_lin(t_A_pick_d1 + 0.05, t_A_pick_d1 + 0.40, (x_D1_1, y_row_A), p_A_d1_lift))
    # Customer A carries Decoy Box 1 out to witness_exit!
    a_exit_pts = _route_table1_to_exit(p_A_d1_lift, witness_exit_idx, side_sign=-t1_dir)
    t_A_exit = 17.2
    d1_box.extend(_chain_waypoints(t_A_pick_d1 + 0.40, t_A_exit, a_exit_pts))
    other_boxes.append({"id": "decoy1_A_witness", "segs": d1_box})

    # Customer A person track
    pA = _PersonTrack("cust_A", col_A)
    start_y_A = -24.0 if sy_A < 260.0 else H + 24.0
    pA.add_free(_chain_waypoints(0.35, t_A_pick_shelf - 0.15, [(116.0, start_y_A), (98.0, sy_A)]))
    pA.add_free([_hold(t_A_pick_shelf - 0.15, t_A_pick_shelf + 0.15, (98.0, sy_A))], fixed_facing=(-1.0, 0.0))
    pA.add_free([_lin(t_A_pick_shelf + 0.15, t_A_walk0, (98.0, sy_A), (86.0, sy_A))], fixed_facing=(1.0, 0.0))
    pA.add_carry(t_A_walk0, t_A_walk1, target_box, offset=18.0)
    pA.add_free([_hold(t_A_walk1, 8.45, (x_T0, y_edge_A))], fixed_facing=(0.0, float(t1_dir)))
    pA.add_free([_lin(8.45, 9.45, (x_T0, y_edge_A), (x_D1_1, y_edge_A))], fixed_facing=(0.0, float(t1_dir)))
    pA.add_free([_hold(9.45, t_A_pick_d1 + 0.40, (x_D1_1, y_edge_A))], fixed_facing=(0.0, float(t1_dir)))
    pA.add_carry(t_A_pick_d1 + 0.40, t_A_exit, d1_box, offset=18.0)
    people.append(pA)

    # Customer B person track (first half: shelf -> Table 1 -> lifts Target Box at t_swap1)
    pB = _PersonTrack("cust_B", col_B)
    start_y_B = -24.0 if sy_B < 260.0 else H + 24.0
    pB.add_free(_chain_waypoints(0.05, t_B_pick_shelf - 0.15, [(126.0, start_y_B), (98.0, sy_B)]))
    pB.add_free([_hold(t_B_pick_shelf - 0.15, t_B_pick_shelf + 0.15, (98.0, sy_B))], fixed_facing=(-1.0, 0.0))
    pB.add_free([_lin(t_B_pick_shelf + 0.15, t_B_pick_shelf + 0.35, (98.0, sy_B), (90.0, sy_B))], fixed_facing=(1.0, 0.0))
    pB.add_carry(t_B_pick_shelf + 0.35, t_B_put_t1 - 0.35, d1_box, offset=18.0)
    pB.add_free([_hold(t_B_put_t1 - 0.35, 7.60, (x_D1_0, y_edge_B))], fixed_facing=(0.0, float(-t1_dir)))
    pB.add_free([_lin(7.60, 8.45, (x_D1_0, y_edge_B), (x_T1, y_edge_B))], fixed_facing=(0.0, float(-t1_dir)))
    pB.add_free([_hold(8.45, t_b_lift_end, (x_T1, y_edge_B))], fixed_facing=(0.0, float(-t1_dir)))
    people.append(pB)

    # Helper to append a bench swap (Left carrier -> Right carrier) onto Target Box
    def _add_bench_swap(
        bid: int,
        left_person: _PersonTrack,
        right_cid: str,
        right_col: int,
        t_arrive_left: float,
        t_pick_right: float,
        left_exit_idx: int,
        slot_choice: int,
        force_outer_exit: bool = False,
    ) -> tuple[_PersonTrack, tuple[float, float], float]:
        """Execute crisp 2-box swap at Bench 2 or Bench 3; returns (right_person, p_right_lift, t_right_depart)."""
        sl = bench_slots(bid)
        y_tgt = sl[slot_choice]
        y_dec = sl[1 - slot_choice]
        t_put_l = t_arrive_left + 0.30
        t_put_r = t_arrive_left + 0.35
        t_shift0 = t_put_r + 0.20
        t_shift1 = t_pick_right - 0.75
        t_pick_l = t_pick_right - 0.45

        p_l_pre = (504.0, y_tgt)
        p_l_dec = (504.0, y_dec)
        p_r_dec = (636.0, y_dec)
        p_r_tgt = (636.0, y_tgt)

        # Target box sits on bench at (BENCH_CX, y_tgt) from t_put_l to t_pick_right + 0.05
        # Lifted strictly inside [t_pick_right + 0.05, t_pick_right + 0.40]!
        target_box.append(_lin(t_arrive_left, t_put_l, p_l_pre, (BENCH_CX, y_tgt)))
        target_box.append(_hold(t_put_l, t_pick_right + 0.05, (BENCH_CX, y_tgt)))
        target_box.append(_lin(t_pick_right + 0.05, t_pick_right + 0.40, (BENCH_CX, y_tgt), p_r_tgt))

        # Decoy box brought by right_person from top/bottom intake -> placed at (BENCH_CX, y_dec) -> picked by left_person -> left_exit_idx!
        enter_y = -24.0 if bid == 2 else H + 24.0
        t_r_enter = max(1.0, t_arrive_left - 2.90)
        enter_pts = [(648.0, enter_y), (648.0, y_dec), p_r_dec]
        dec_box: list[tuple] = _chain_waypoints(t_r_enter, t_put_r - 0.30, enter_pts, bulges=[10.0 if bid == 2 else -10.0, 0.0])
        dec_box.append(_lin(t_put_r - 0.30, t_put_r, p_r_dec, (BENCH_CX, y_dec)))
        dec_box.append(_hold(t_put_r, t_pick_l - 0.15, (BENCH_CX, y_dec)))
        dec_box.append(_lin(t_pick_l - 0.15, t_pick_l + 0.20, (BENCH_CX, y_dec), p_l_dec))
        l_exit_pts = _route_bench_left_to_exit(p_l_dec, bid, left_exit_idx, force_outer=force_outer_exit)
        t_l_exit = min(float(DURATION) + 0.4, t_pick_l + 5.8)
        dec_box.extend(_chain_waypoints(t_pick_l + 0.20, t_l_exit, l_exit_pts))
        other_boxes.append({"id": f"bench{bid}_decoy_{right_cid}", "segs": dec_box})

        # Left person: puts Target -> shifts vertically to y_dec -> picks Decoy -> exits!
        left_person.add_free([_hold(t_arrive_left, t_shift0, (BENCH_LEFT_X, y_tgt))], fixed_facing=(1.0, 0.0))
        left_person.add_free([_lin(t_shift0, t_shift1, (BENCH_LEFT_X, y_tgt), (BENCH_LEFT_X, y_dec))], fixed_facing=(1.0, 0.0))
        left_person.add_free([_hold(t_shift1, t_pick_l + 0.20, (BENCH_LEFT_X, y_dec))], fixed_facing=(1.0, 0.0))
        left_person.add_carry(t_pick_l + 0.20, t_l_exit, dec_box, offset=18.0)

        # Right person: arrives with Decoy -> puts Decoy -> shifts vertically to y_tgt -> picks Target!
        pR = _PersonTrack(right_cid, right_col)
        pR.add_carry(t_r_enter, t_put_r - 0.30, dec_box, offset=18.0)
        pR.add_free([_hold(t_put_r - 0.30, t_shift0, (BENCH_RIGHT_X, y_dec))], fixed_facing=(-1.0, 0.0))
        pR.add_free([_lin(t_shift0, t_shift1, (BENCH_RIGHT_X, y_dec), (BENCH_RIGHT_X, y_tgt))], fixed_facing=(-1.0, 0.0))
        pR.add_free([_hold(t_shift1, t_pick_right + 0.40, (BENCH_RIGHT_X, y_tgt))], fixed_facing=(-1.0, 0.0))
        people.append(pR)
        return pR, p_r_tgt, t_pick_right + 0.40

    # ================================================================
    # 2. BRANCH BY n_carriers (2, 3, or 4)
    # ================================================================
    if n_carriers == 2:
        # Customer B carries Target Box from Table 1 -> final_exit!
        # Weaves through Middle Plaza (Crossing #2), Central Aisle -> Right Plaza (Crossing #3), Right Plaza (Crossing #4)
        # while a realistic ambient decoy swap happens on the opposite Bench!
        t_b0 = t_b_clear
        t_exit_final = 24.8
        ey_f = EXIT_YS[final_exit_idx]

        # Middle plaza crossing #2
        t_c2 = t_b0 + 1.85
        y_c2 = 344.0 if t1_dir == 1 else 176.0
        p_c2 = (474.0, y_c2)
        v2_u = _norm2(506.0 - p_B_clear[0], 260.0 - p_B_clear[1])
        v_c2 = (v2_u[0] * 86.0, v2_u[1] * 86.0)

        # Walk through Central Aisle (506, 260) -> (628, 260) -> Right Plaza Crossing #3 at (660, 260)!
        t_aisle_in = t_c2 + 1.45
        t_aisle_out = t_aisle_in + 1.45
        t_c3 = t_aisle_out + 1.35
        p_c3 = (662.0, 260.0)
        y_c4_pref = _clamp(ey_f, 96.0, 424.0)
        if abs(y_c4_pref - 260.0) < 72.0:
            y_c4_pref = 352.0 if ey_f >= 260.0 else 168.0
        v3_u = _norm2(688.0 - 628.0, y_c4_pref - 260.0)
        v_c3 = (v3_u[0] * 88.0, v3_u[1] * 88.0)

        # Right plaza crossing #4 before exiting final_exit
        t_mid34 = 0.5 * (t_c3 + 21.4)
        p_mid34 = (676.0, 0.5 * (260.0 + y_c4_pref))
        t_c4 = 21.4
        p_c4 = (690.0, y_c4_pref)
        v4_u = _norm2(EXIT_DOOR_X - p_c4[0], ey_f - p_c4[1])
        v_c4 = (v4_u[0] * 88.0, v4_u[1] * 88.0)

        s2 = _make_leg_with_const_window(t_b0, t_aisle_in, p_B_clear, (506.0, 260.0), t_c2, p_c2, v_c2, half_win=0.40)
        s_aisle = [_lin(t_aisle_in, t_aisle_out, (506.0, 260.0), (628.0, 260.0))]
        s3 = _make_leg_with_const_window(t_aisle_out, t_mid34, (628.0, 260.0), p_mid34, t_c3, p_c3, v_c3, half_win=0.40)
        s4 = _make_leg_with_const_window(t_mid34, t_exit_final - 0.50, p_mid34, (EXIT_DOOR_X, ey_f), t_c4, p_c4, v_c4, half_win=0.40)
        s_out = [_lin(t_exit_final - 0.50, t_exit_final + 0.15, (EXIT_DOOR_X, ey_f), (W + 34.0, ey_f))]

        target_box.extend(s2 + s_aisle + s3 + s4 + s_out)
        pB.add_carry(t_b_lift_end, t_exit_final + 0.15, target_box, offset=18.0)

        scheduled_crossings.append((t_c2, p_c2, v_c2, col_B, None))
        scheduled_crossings.append((t_c3, p_c3, v_c3, col_B, None))
        scheduled_crossings.append((t_c4, p_c4, v_c4, col_B, decoy_cross_exit_idx))

        # Ambient decoy swap on OPPOSITE bench (Bench 2 if t1_dir==1 else Bench 3) using outer wall aisle!
        dbid = 2 if t1_dir == 1 else 3
        db_sl = bench_slots(dbid)
        db_wall_y = -26.0 if dbid == 2 else H + 26.0
        db_lane_y = 62.0 if dbid == 2 else 458.0
        t_ds_arr = 14.2
        t_ds_pick = 16.8
        ds_box1 = _chain_waypoints(11.4, t_ds_arr, [(466.0, db_wall_y), (484.0, db_sl[0]), (504.0, db_sl[0])])
        ds_box1.append(_lin(t_ds_arr, t_ds_arr + 0.30, (504.0, db_sl[0]), (BENCH_CX, db_sl[0])))
        ds_box1.append(_hold(t_ds_arr + 0.30, t_ds_pick + 0.05, (BENCH_CX, db_sl[0])))
        ds_box1.append(_lin(t_ds_pick + 0.05, t_ds_pick + 0.40, (BENCH_CX, db_sl[0]), (636.0, db_sl[0])))
        ds_box1.extend(_chain_waypoints(t_ds_pick + 0.40, 20.6, [(636.0, db_sl[0]), (648.0, db_lane_y), (648.0, db_wall_y)]))
        other_boxes.append({"id": f"decoy_bench{dbid}_a", "segs": ds_box1})

        ds_box2 = _chain_waypoints(11.6, t_ds_arr + 0.05, [(644.0, db_wall_y), (644.0, db_sl[1]), (636.0, db_sl[1])])
        ds_box2.append(_lin(t_ds_arr + 0.05, t_ds_arr + 0.35, (636.0, db_sl[1]), (BENCH_CX, db_sl[1])))
        ds_box2.append(_hold(t_ds_arr + 0.35, t_ds_pick - 0.55, (BENCH_CX, db_sl[1])))
        ds_box2.append(_lin(t_ds_pick - 0.55, t_ds_pick - 0.20, (BENCH_CX, db_sl[1]), (504.0, db_sl[1])))
        ds_box2.extend(_chain_waypoints(t_ds_pick - 0.20, 20.2, [(504.0, db_sl[1]), (468.0, db_lane_y), (468.0, db_wall_y)]))
        other_boxes.append({"id": f"decoy_bench{dbid}_b", "segs": ds_box2})

        pC = _PersonTrack("cust_C_decoy", col_C)
        pC.add_carry(11.4, t_ds_arr, ds_box1, offset=18.0)
        pC.add_free([_hold(t_ds_arr, t_ds_arr + 0.55, (BENCH_LEFT_X, db_sl[0]))], fixed_facing=(1.0, 0.0))
        pC.add_free([_lin(t_ds_arr + 0.55, t_ds_pick - 0.85, (BENCH_LEFT_X, db_sl[0]), (BENCH_LEFT_X, db_sl[1]))], fixed_facing=(1.0, 0.0))
        pC.add_free([_hold(t_ds_pick - 0.85, t_ds_pick - 0.20, (BENCH_LEFT_X, db_sl[1]))], fixed_facing=(1.0, 0.0))
        pC.add_carry(t_ds_pick - 0.20, 20.2, ds_box2, offset=18.0)
        people.append(pC)

        pD = _PersonTrack("cust_D_decoy", col_D)
        pD.add_carry(11.6, t_ds_arr + 0.05, ds_box2, offset=18.0)
        pD.add_free([_hold(t_ds_arr + 0.05, t_ds_arr + 0.55, (BENCH_RIGHT_X, db_sl[1]))], fixed_facing=(-1.0, 0.0))
        pD.add_free([_lin(t_ds_arr + 0.55, t_ds_pick - 0.80, (BENCH_RIGHT_X, db_sl[1]), (BENCH_RIGHT_X, db_sl[0]))], fixed_facing=(-1.0, 0.0))
        pD.add_free([_hold(t_ds_pick - 0.80, t_ds_pick + 0.40, (BENCH_RIGHT_X, db_sl[0]))], fixed_facing=(-1.0, 0.0))
        pD.add_carry(t_ds_pick + 0.40, 20.6, ds_box1, offset=18.0)
        people.append(pD)

    elif n_carriers == 3:
        # Leg 2: Customer B carries Target from Table 1 -> Swap Bench (bench_first)
        slot2 = r.choice([0, 1])
        y_tgt2 = bench_slots(bench_first)[slot2]
        t_b0 = t_b_clear
        t_arr_b2 = t_swap2 - 2.35
        p_b2_pre = (504.0, y_tgt2)

        # Crossing #2 in Middle Plaza (centered at x = 474!)
        t_c2 = 0.5 * (t_b0 + t_arr_b2)
        y_c2 = _clamp(0.45 * y_out_B + 0.55 * y_tgt2, 92.0, 428.0)
        p_c2 = (474.0, y_c2)
        v2_u = _norm2(p_b2_pre[0] - p_B_clear[0], p_b2_pre[1] - p_B_clear[1])
        v_c2 = (v2_u[0] * 86.0, v2_u[1] * 86.0)

        leg2_segs = _make_leg_with_const_window(
            t_b0, t_arr_b2, p_B_clear, p_b2_pre, t_c2, p_c2, v_c2, half_win=0.40
        )
        target_box.extend(leg2_segs)
        pB.add_carry(t_b_lift_end, t_arr_b2, target_box, offset=18.0)
        scheduled_crossings.append((t_c2, p_c2, v_c2, col_B, None))

        # Swap #2 at bench_first: B -> C at t_swap2!
        pC, p_C_lift, t_c0 = _add_bench_swap(
            bench_first, pB, "cust_C", col_C, t_arr_b2, t_swap2, exit_B_idx, slot2, force_outer_exit=True
        )

        # Leg 3: Customer C carries Target from bench_first right edge -> final_exit!
        ey_f = EXIT_YS[final_exit_idx]
        dist_leg3 = math.hypot(EXIT_DOOR_X - p_C_lift[0], ey_f - p_C_lift[1])
        dt_walk3 = _clamp(dist_leg3 / 74.0, 2.30, 5.40)
        t_exit_final = min(25.8, t_c0 + dt_walk3 + 0.50)
        t_c4 = 0.5 * (t_c0 + (t_exit_final - 0.50))
        x_c4 = _clamp(0.5 * (p_C_lift[0] + EXIT_DOOR_X), 672.0, 704.0)
        y_c4 = _clamp(0.50 * p_C_lift[1] + 0.50 * ey_f, 84.0, 436.0)
        p_c4 = (x_c4, y_c4)
        v4_u = _norm2(EXIT_DOOR_X - p_C_lift[0], ey_f - p_C_lift[1])
        spd4 = _clamp(dist_leg3 / max(1.8, t_exit_final - 0.50 - t_c0) * 1.05, 68.0, 92.0)
        v_c4 = (v4_u[0] * spd4, v4_u[1] * spd4)

        leg3_segs = _make_leg_with_const_window(
            t_c0, t_exit_final - 0.50, p_C_lift, (EXIT_DOOR_X, ey_f), t_c4, p_c4, v_c4, half_win=0.38
        )
        leg3_segs.append(_lin(t_exit_final - 0.50, t_exit_final + 0.15, (EXIT_DOOR_X, ey_f), (W + 34.0, ey_f)))
        target_box.extend(leg3_segs)
        pC.add_carry(t_c0, t_exit_final + 0.15, target_box, offset=18.0)
        scheduled_crossings.append((t_c4, p_c4, v_c4, col_C, decoy_cross_exit_idx))

    else:
        # n_carriers == 4: A -> (Table 1) -> B -> (bench_first) -> C -> (bench_second) -> D -> final_exit!
        slot2 = r.choice([0, 1])
        slot3 = r.choice([0, 1])
        y_tgt2 = bench_slots(bench_first)[slot2]
        y_tgt3 = bench_slots(bench_second)[slot3]

        # Leg 2: B carries Target from Table 1 -> bench_first
        t_b0 = t_b_clear
        t_arr_b2 = t_swap2 - 2.15  # 11.85s
        p_b2_pre = (504.0, y_tgt2)

        t_c2 = 0.5 * (t_b0 + t_arr_b2)
        y_c2 = _clamp(0.48 * y_out_B + 0.52 * y_tgt2, 92.0, 428.0)
        p_c2 = (474.0, y_c2)
        v2_u = _norm2(p_b2_pre[0] - p_B_clear[0], p_b2_pre[1] - p_B_clear[1])
        v_c2 = (v2_u[0] * 88.0, v2_u[1] * 88.0)

        leg2_segs = _make_leg_with_const_window(
            t_b0, t_arr_b2, p_B_clear, p_b2_pre, t_c2, p_c2, v_c2, half_win=0.38
        )
        target_box.extend(leg2_segs)
        pB.add_carry(t_b_lift_end, t_arr_b2, target_box, offset=18.0)
        scheduled_crossings.append((t_c2, p_c2, v_c2, col_B, None))

        # Swap #2 at bench_first: B -> C at t_swap2 (14.0s)
        pC, p_C_lift, t_c0 = _add_bench_swap(
            bench_first, pB, "cust_C", col_C, t_arr_b2, t_swap2, exit_B_idx, slot2, force_outer_exit=True
        )

        # Leg 3: C carries Target cleanly around benches!
        # (636, y_tgt2) -> (636, 260) -> straight horizontal through Central Aisle -> Middle Plaza Crossing #3 at (482, 260) -> (504, y_tgt3)!
        t_arr_b3 = t_swap3 - 2.25  # 18.75s or 19.75s
        p_b3_pre = (504.0, y_tgt3)
        dt_leg3 = t_arr_b3 - t_c0
        t_c_down = t_c0 + dt_leg3 * 0.24
        t_c3 = t_c0 + dt_leg3 * 0.62
        hw_c3 = 0.38
        p_c3 = (482.0, 260.0)
        v_c3 = (-84.0, 0.0)
        p_c3_a = (p_c3[0] - v_c3[0] * hw_c3, 260.0)  # (513.92, 260.0)
        p_c3_b = (p_c3[0] + v_c3[0] * hw_c3, 260.0)  # (450.08, 260.0)
        t_c3_a = t_c3 - hw_c3
        t_c3_b = t_c3 + hw_c3
        pc_c3_out = (450.0, 0.5 * (260.0 + y_tgt3))

        leg3_segs = [
            _lin(t_c0, t_c_down, p_C_lift, (636.0, 260.0)),
            _lin(t_c_down, t_c3_a, (636.0, 260.0), p_c3_a),
            _lin(t_c3_a, t_c3_b, p_c3_a, p_c3_b),
            (t_c3_b, t_arr_b3, p_c3_b, pc_c3_out, p_b3_pre),
        ]
        target_box.extend(leg3_segs)
        pC.add_carry(t_c0, t_arr_b3, target_box, offset=18.0)
        scheduled_crossings.append((t_c3, p_c3, v_c3, col_C, None))

        # Swap #3 at bench_second: C -> D at t_swap3 (21.0 or 22.0)!
        pD, p_D_lift, t_d0 = _add_bench_swap(
            bench_second, pC, "cust_D", col_D, t_arr_b3, t_swap3, exit_C_idx, slot3, force_outer_exit=True
        )

        # Leg 4: D carries Target from bench_second right edge -> final_exit!
        ey_f = EXIT_YS[final_exit_idx]
        dist_leg4 = math.hypot(EXIT_DOOR_X - p_D_lift[0], ey_f - p_D_lift[1])
        dt_walk4 = _clamp(dist_leg4 / 76.0, 2.20, 4.20)
        t_exit_final = min(26.2, t_d0 + dt_walk4 + 0.45)
        t_c4 = 0.5 * (t_d0 + (t_exit_final - 0.45))
        x_c4 = _clamp(0.5 * (p_D_lift[0] + EXIT_DOOR_X), 672.0, 704.0)
        y_c4 = _clamp(0.50 * p_D_lift[1] + 0.50 * ey_f, 84.0, 436.0)
        p_c4 = (x_c4, y_c4)
        v4_u = _norm2(EXIT_DOOR_X - p_D_lift[0], ey_f - p_D_lift[1])
        spd4 = _clamp(dist_leg4 / max(1.8, t_exit_final - 0.45 - t_d0) * 1.05, 68.0, 94.0)
        v_c4 = (v4_u[0] * spd4, v4_u[1] * spd4)

        leg4_segs = _make_leg_with_const_window(
            t_d0, t_exit_final - 0.45, p_D_lift, (EXIT_DOOR_X, ey_f), t_c4, p_c4, v_c4, half_win=0.38
        )
        leg4_segs.append(_lin(t_exit_final - 0.45, t_exit_final + 0.15, (EXIT_DOOR_X, ey_f), (W + 34.0, ey_f)))
        target_box.extend(leg4_segs)
        pD.add_carry(t_d0, t_exit_final + 0.15, target_box, offset=18.0)
        scheduled_crossings.append((t_c4, p_c4, v_c4, col_D, decoy_cross_exit_idx))

    # ================================================================
    # 3. TABLE 1 OTHER BOXES (Decoy 2 sliding X-crossing + Decoy 3 resting)
    # ================================================================
    # Decoy 2: Shelf slot_E -> Table 1 side A -> slides X-crossing under hanging sign -> picked by G -> exits!
    sy_E = SHELF_YS[slot_E]
    t_E_pick = 1.00
    t_E_put = 4.65
    t_G_pick = 10.05
    p_E_t1_pre = (x_D2_0, y_out_A)
    p_G_lift = (x_D2_1, y_out_B)
    mid_E_y = 66.0 if t1_dir == 1 else 454.0

    d2_box: list[tuple] = [
        _hold(0.0, t_E_pick - 0.15, (SHELF_X, sy_E)),
        _lin(t_E_pick - 0.15, t_E_pick + 0.15, (SHELF_X, sy_E), (82.0, sy_E)),
        _lin(t_E_pick + 0.15, t_E_pick + 0.35, (82.0, sy_E), (108.0, sy_E)),
    ]
    d2_box.extend(_chain_waypoints(
        t_E_pick + 0.35, t_E_put - 0.35,
        [(108.0, sy_E), (176.0, mid_E_y), (x_D2_0, mid_E_y), p_E_t1_pre],
        bulges=[-8.0 * t1_dir, 0.0, 0.0],
    ))
    d2_box.append(_lin(t_E_put - 0.35, t_E_put, p_E_t1_pre, (x_D2_0, y_row_A)))
    d2_box.append(_hold(t_E_put, t_slide_D2_0, (x_D2_0, y_row_A)))
    d2_box.append(_lin(t_slide_D2_0, t_slide_D2_1, (x_D2_0, y_row_A), (x_D2_1, y_row_B)))
    d2_box.append(_hold(t_slide_D2_1, t_G_pick + 0.05, (x_D2_1, y_row_B)))
    d2_box.append(_lin(t_G_pick + 0.05, t_G_pick + 0.40, (x_D2_1, y_row_B), p_G_lift))
    # Customer G carries Decoy 2 away cleanly to top/bottom exit doorway (avoiding Target Box!)
    g_exit_y = H + 28.0 if t1_dir == 1 else -28.0
    d2_box.extend(_chain_waypoints(t_G_pick + 0.40, 13.4, [p_G_lift, (216.0, 444.0 if t1_dir == 1 else 76.0), (190.0, g_exit_y)]))
    other_boxes.append({"id": "decoy2_t1_xcross", "segs": d2_box})

    pE = _PersonTrack("cust_E", r.randrange(len(JACKET_PALETTE)))
    sy_E_ent = -24.0 if sy_E < 260.0 else H + 24.0
    pE.add_free(_chain_waypoints(0.05, t_E_pick - 0.15, [(118.0, sy_E_ent), (98.0, sy_E)]))
    pE.add_free([_hold(t_E_pick - 0.15, t_E_pick + 0.15, (98.0, sy_E))], fixed_facing=(-1.0, 0.0))
    pE.add_free([_lin(t_E_pick + 0.15, t_E_pick + 0.35, (98.0, sy_E), (90.0, sy_E))], fixed_facing=(1.0, 0.0))
    pE.add_carry(t_E_pick + 0.35, t_E_put - 0.35, d2_box, offset=18.0)
    pE.add_free([_hold(t_E_put - 0.35, t_E_put + 0.15, (x_D2_0, y_edge_A))], fixed_facing=(0.0, float(t1_dir)))
    e_leave_y = -26.0 if t1_dir == 1 else H + 26.0
    pE.add_free(_chain_waypoints(t_E_put + 0.15, 7.2, [(x_D2_0, y_edge_A), (x_D2_0 + 25.0, e_leave_y)]))
    people.append(pE)

    pG = _PersonTrack("cust_G", r.randrange(len(JACKET_PALETTE)))
    g_enter_y = H + 26.0 if t1_dir == 1 else -26.0
    pG.add_free(_chain_waypoints(8.0, t_G_pick - 0.25, [(x_D2_1 - 24.0, g_enter_y), (x_D2_1, y_edge_B)]))
    pG.add_free([_hold(t_G_pick - 0.25, t_G_pick + 0.40, (x_D2_1, y_edge_B))], fixed_facing=(0.0, float(-t1_dir)))
    pG.add_carry(t_G_pick + 0.40, 13.4, d2_box, offset=18.0)
    people.append(pG)

    # Decoy 3: rests visibly on Table 1 side A (so 4 identical boxes occupy Table 1 simultaneously!) -> picked by F at t=11.6s
    t_F_pick = 11.6
    p_F_lift = (x_D3, y_out_A)
    f_leave_y = -28.0 if t1_dir == 1 else H + 28.0
    d3_box: list[tuple] = [
        _hold(0.0, t_F_pick + 0.05, (x_D3, y_row_A)),
        _lin(t_F_pick + 0.05, t_F_pick + 0.40, (x_D3, y_row_A), p_F_lift),
    ]
    d3_box.extend(_chain_waypoints(t_F_pick + 0.40, 14.6, [p_F_lift, (200.0, 74.0 if t1_dir == 1 else 446.0), (170.0, f_leave_y)]))
    other_boxes.append({"id": "decoy3_t1_rest", "segs": d3_box})

    pF = _PersonTrack("cust_F", r.randrange(len(JACKET_PALETTE)))
    pF.add_free(_chain_waypoints(9.8, t_F_pick - 0.20, [(x_D3 - 26.0, f_leave_y), (x_D3, y_edge_A)]))
    pF.add_free([_hold(t_F_pick - 0.20, t_F_pick + 0.40, (x_D3, y_edge_A))], fixed_facing=(0.0, float(t1_dir)))
    pF.add_carry(t_F_pick + 0.40, 14.6, d3_box, offset=18.0)
    people.append(pF)

    # ================================================================
    # 4. CHOREOGRAPHED CLOSE 2D CROSSING CUSTOMERS (H, I, J, K) + REMAINING SHELF CUSTOMERS
    # ================================================================
    all_box_segs: list[list[tuple]] = [target_box] + [b["segs"] for b in other_boxes]
    used_shelf_slots = {target_slot, slot_B, slot_E}
    avail_shelf = [slot_H, slot_I, slot_J]
    actual_decoy_cross_exit = decoy_cross_exit_idx

    for idx_cr, (tc, pc, vc, cr_col, pref_exit) in enumerate(scheduled_crossings):
        # For Crossing #1 (in Left Plaza), optionally pick one of the remaining shelf boxes!
        sh_sl = None
        sh_t = None
        if idx_cr == 0 and avail_shelf:
            # Check if picking from shelf_H is geometrically clean
            cand_sl = avail_shelf[0]
            res_cr = _build_crossing_partner(
                f"cross_{idx_cr}", cr_col, tc, pc, vc, r, all_box_segs,
                preferred_exit_idx=pref_exit, avoid_exits={final_exit_idx, witness_exit_idx},
                shelf_slot=cand_sl, t_shelf_pick=1.65,
            )
            if res_cr is not None:
                avail_shelf.pop(0)
                used_shelf_slots.add(cand_sl)
            else:
                res_cr = _build_crossing_partner(
                    f"cross_{idx_cr}", cr_col, tc, pc, vc, r, all_box_segs,
                    preferred_exit_idx=pref_exit, avoid_exits={final_exit_idx, witness_exit_idx},
                )
        else:
            res_cr = _build_crossing_partner(
                f"cross_{idx_cr}", cr_col, tc, pc, vc, r, all_box_segs,
                preferred_exit_idx=pref_exit, avoid_exits={final_exit_idx, witness_exit_idx},
            )
        if res_cr is None:
            raise ValueError(f"Could not place crossing {idx_cr} at t={tc:.2f}")
        b_segs, p_tr, ch_ex = res_cr
        other_boxes.append({"id": f"cross_box_{idx_cr}", "segs": b_segs})
        all_box_segs.append(b_segs)
        people.append(p_tr)
        if pref_exit is not None and ch_ex is not None:
            actual_decoy_cross_exit = ch_ex

    # Remaining shelf boxes: picked up smoothly by additional customers so shelf gradually empties naturally!
    rem_pick_times = [6.4, 15.6, 19.8]
    for k_rem, sl in enumerate(avail_shelf):
        sy = SHELF_YS[sl]
        tp = rem_pick_times[k_rem % len(rem_pick_times)] + r.uniform(-0.3, 0.3)
        leave_y = -28.0 if sy < 260.0 else H + 28.0
        rb_segs: list[tuple] = [
            _hold(0.0, tp - 0.15, (SHELF_X, sy)),
            _lin(tp - 0.15, tp + 0.15, (SHELF_X, sy), (82.0, sy)),
            _lin(tp + 0.15, tp + 0.35, (82.0, sy), (108.0, sy)),
        ]
        rb_segs.extend(_chain_waypoints(tp + 0.35, tp + 3.4, [(108.0, sy), (140.0, sy * 0.5 + (40.0 if leave_y < 0 else 480.0) * 0.5), (140.0, leave_y)]))
        other_boxes.append({"id": f"shelf_rem_{sl}", "segs": rb_segs})
        all_box_segs.append(rb_segs)

        pR = _PersonTrack(f"cust_shelf_{sl}", r.randrange(len(JACKET_PALETTE)))
        pR.add_free(_chain_waypoints(max(0.1, tp - 1.7), tp - 0.15, [(132.0, leave_y), (98.0, sy)]))
        pR.add_free([_hold(tp - 0.15, tp + 0.15, (98.0, sy))], fixed_facing=(-1.0, 0.0))
        pR.add_free([_lin(tp + 0.15, tp + 0.35, (98.0, sy), (90.0, sy))], fixed_facing=(1.0, 0.0))
        pR.add_carry(tp + 0.35, tp + 3.4, rb_segs, offset=18.0)
        people.append(pR)

    # ================================================================
    # 5. STATION STAFF (Shelf Staff + Table 1 Staff — distinct teal-gray vest!)
    # ================================================================
    staff_shelf = _PersonTrack("staff_shelf", -1, is_staff=True)
    park_y = 470.0 if sy_A > 260.0 else 56.0
    staff_shelf.add_free([
        _lin(0.0, 0.38, (112.0, 260.0), (102.0, sy_A)),
    ], fixed_facing=(-1.0, 0.0))
    staff_shelf.add_free([
        _hold(0.38, 1.42, (102.0, sy_A)),
    ], fixed_facing=(-1.0, 0.0))
    staff_shelf.add_free(_chain_waypoints(1.42, 3.0, [(102.0, sy_A), (112.0, park_y)]))
    staff_shelf.add_free([_hold(3.0, float(DURATION) + 1.0, (112.0, park_y))], fixed_facing=(1.0, 0.0))
    people.append(staff_shelf)

    staff_t1 = _PersonTrack("staff_table1", -1, is_staff=True)
    staff_t1.add_free([
        _hold(0.0, 5.95, (224.0, 260.0)),
        _lin(5.95, 6.90, (224.0, 260.0), (224.0, 200.0 if t1_dir == 1 else 320.0)),
        _lin(6.90, 8.20, (224.0, 200.0 if t1_dir == 1 else 320.0), (224.0, 320.0 if t1_dir == 1 else 200.0)),
        _lin(8.20, 9.35, (224.0, 320.0 if t1_dir == 1 else 200.0), (224.0, 260.0)),
        _hold(9.35, float(DURATION) + 1.0, (224.0, 260.0)),
    ], fixed_facing=(1.0, 0.0))
    people.append(staff_t1)

    # ================================================================
    # 6. GLOBAL PHYSICS, CLEARANCE & ANTI-PILEUP VALIDATOR!
    # ================================================================
    cross_times = [c[0] for c in scheduled_crossings]
    for f in range(N_FRAMES):
        tf = f / FPS
        tev = _eval_segs(target_box, tf)
        tpos = (tev[0], tev[1]) if (tev is not None and 0 <= tev[0] <= W and 0 <= tev[1] <= H) else None

        # Collect all visible boxes at frame f
        vis_boxes: list[tuple[int, float, float]] = []
        for idx_b, bsegs in enumerate(all_box_segs):
            ev = _eval_segs(bsegs, tf)
            if ev is not None and 0.0 <= ev[0] <= W and 0.0 <= ev[1] <= H:
                vis_boxes.append((idx_b, ev[0], ev[1]))

        # 6a. NO 3-way pileup anywhere in frame!
        for i in range(len(vis_boxes)):
            bi, xi, yi = vis_boxes[i]
            near = 0
            for j in range(len(vis_boxes)):
                if i == j:
                    continue
                if math.hypot(xi - vis_boxes[j][1], yi - vis_boxes[j][2]) < 46.0:
                    near += 1
            if near >= 2:
                raise ValueError(f"3-way box cluster near box {bi} at t={tf:.2f}")

        # 6b. Target box must NEVER collide with any non-crossing box (< 36px)!
        if tpos is not None:
            in_sched_win = any(abs(tf - tc) <= 0.62 for tc in cross_times)
            near_cnt = 0
            for bj, xj, yj in vis_boxes:
                if bj == 0:
                    continue
                d = math.hypot(tpos[0] - xj, tpos[1] - yj)
                if d < 36.0:
                    near_cnt += 1
                    if not in_sched_win:
                        raise ValueError(f"Unexpected box {bj} within {d:.1f}px of target at t={tf:.2f}")
            if near_cnt >= 2:
                raise ValueError(f"Multiple boxes near target at t={tf:.2f}")

        # 6c. Target box must never walk through solid furniture interior except when sitting/sliding on Table1/Bench2/3/Shelf!
        if tpos is not None and tf > t_A_pick_shelf + 0.35:
            in_t1 = _in_rect(tpos[0], tpos[1], TABLE1_BOX, pad=0.0)
            in_b2 = _in_rect(tpos[0], tpos[1], BENCH2_BOX, pad=0.0)
            in_b3 = _in_rect(tpos[0], tpos[1], BENCH3_BOX, pad=0.0)
            if in_b2 and n_carriers == 2:
                raise ValueError(f"Target hit Bench 2 in N=2 at t={tf:.2f}")
            if in_b3 and n_carriers == 2:
                raise ValueError(f"Target hit Bench 3 in N=2 at t={tf:.2f}")
            if n_carriers == 3:
                in_first = in_b2 if bench_first == 2 else in_b3
                in_unused = in_b3 if bench_first == 2 else in_b2
                if in_unused:
                    raise ValueError(f"Target hit unused bench at t={tf:.2f}")
                if in_first and not (t_swap2 - 2.40 <= tf <= t_swap2 + 0.45):
                    raise ValueError(f"Target clipped swap bench outside swap2 at t={tf:.2f}")
            if n_carriers == 4:
                # Bench_first only allowed during [t_swap2 - 2.2, t_swap2 + 0.45]; Bench_second during [t_swap3 - 2.3, t_swap3 + 0.45]
                in_first = in_b2 if bench_first == 2 else in_b3
                in_second = in_b3 if bench_first == 2 else in_b2
                if in_first and not (t_swap2 - 2.20 <= tf <= t_swap2 + 0.45):
                    raise ValueError(f"Target clipped first bench outside swap2 at t={tf:.2f}")
                if in_second and not (t_swap3 - 2.30 <= tf <= t_swap3 + 0.45):
                    raise ValueError(f"Target clipped second bench outside swap3 at t={tf:.2f}")
            if in_t1 and (tf < t_A_put_t1 - 0.40 or tf > t_swap1 + 0.45):
                raise ValueError(f"Target clipped Table 1 outside swap1 at t={tf:.2f}")

    # Verify each scheduled crossing genuinely merges (d_min < 16px) and cleanly separates!
    for idx_cr, (tc, _, _, _, _) in enumerate(scheduled_crossings):
        # Find corresponding crossing box
        cb_segs = [b["segs"] for b in other_boxes if b["id"] == f"cross_box_{idx_cr}"][0]
        d_min = 999.0
        overlap_frames = 0
        for f in range(max(0, int((tc - 0.5) * FPS)), min(N_FRAMES, int((tc + 0.5) * FPS) + 1)):
            tf = f / FPS
            e0 = _eval_segs(target_box, tf)
            e1 = _eval_segs(cb_segs, tf)
            if e0 and e1:
                d = math.hypot(e0[0] - e1[0], e0[1] - e1[1])
                if d < d_min:
                    d_min = d
                if abs(e0[0] - e1[0]) < 24.0 and abs(e0[1] - e1[1]) < 20.0:
                    overlap_frames += 1
        if d_min > 16.0 or overlap_frames < 4 or overlap_frames > 11:
            raise ValueError(f"Crossing {idx_cr} bad merge: d_min={d_min:.1f}, frames={overlap_frames}")

    last_sec = int(round(t_last_swap))
    mmss = f"{last_sec // 60:02d}:{last_sec % 60:02d}"

    return {
        "seed": seed,
        "n_carriers": n_carriers,
        "item_key": item_key,
        "item_short": item_short,
        "item_desc": item_desc,
        "target_slot": target_slot,
        "t_reveal_0": t_reveal_0,
        "t_reveal_1": t_reveal_1,
        "t1_dir": t1_dir,
        "t1_dx": t1_dx,
        "final_exit": EXIT_NAMES[final_exit_idx],
        "final_exit_idx": final_exit_idx,
        "witness_exit": EXIT_NAMES[witness_exit_idx],
        "witness_exit_idx": witness_exit_idx,
        "penultimate_exit": EXIT_NAMES[penult_exit_idx],
        "penultimate_swap_sec": penult_swap_sec,
        "crossing_decoy_exit": EXIT_NAMES[actual_decoy_cross_exit],
        "last_swap_sec": last_sec,
        "last_swap_mmss": mmss,
        "t_swap1": t_swap1,
        "target_box": target_box,
        "other_boxes": other_boxes,
        "people": people,
        "num_customers": sum(1 for p in people if not p.is_staff),
    }


_SPEC_CACHE: dict[int, dict[str, Any]] = {}


def spec(seed: int) -> dict[str, Any]:
    if seed in _SPEC_CACHE:
        return _SPEC_CACHE[seed]
    last_err = None
    for attempt in range(40):
        try:
            s = _spec_try(seed, attempt)
            _SPEC_CACHE[seed] = s
            return s
        except ValueError as e:
            last_err = e
    raise RuntimeError(f"Failed to generate valid X15 spec for seed={seed}: {last_err}")


def note_content(seed: int) -> str:
    s = spec(seed)
    r = rng(seed, "X15_note")
    station = r.choice(["梧桐苑西门驿站", "青枫里社区驿站", "景明花园北口驿站", "云溪路二号驿站"])
    customer = r.choice(["林嘉宁", "周明远", "陈思琪", "许文轩", "顾清禾", "沈知行"])
    staff = r.choice(["小赵", "小吴", "小郑", "小冯"])
    return (
        "快递驿站顾客求助单\n"
        "==================\n"
        f"登记驿站：{station}\n"
        f"求助顾客：{customer}　　值班前台：{staff}\n"
        "\n"
        "情况说明：\n"
        f"1. 晚高峰我来取自己的快递，里面装的是{s['item_desc']}。监控刚开头那会儿，货架旁的工作人员打开过那个牛皮纸箱核对里面的物品，核对完就重新封好放回货架了。\n"
        "2. 这批包裹用的都是同款无字牛皮纸箱，外观看不出任何区别。等我忙完过去取件时，那个纸箱已经不见了。\n"
        f"3. 前台值班同事说他当时扫了一眼，记得从货架抱走那个纸箱的顾客后来是从 {s['witness_exit']} 走出去的。但我顺着 {s['witness_exit']} 外面找了一圈都没找到，不知道中间是不是在台子上跟别人拿混了。\n"
        "4. 麻烦帮忙把监控从头到尾仔细看一遍，确认我的纸箱最后到底是从哪个口被带走的、全过程一共有几位不同顾客经手拿过这个纸箱（不算站内工作人员），以及最后带走箱子的那位顾客是什么时候接手拿起来的。\n"
    )


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    return {
        "final_exit": s["final_exit"],
        "n_carriers": s["n_carriers"],
        "last_swap_sec": s["last_swap_sec"],
        "last_swap_mmss": s["last_swap_mmss"],
        "witness_exit": s["witness_exit"],
        "penultimate_exit": s["penultimate_exit"],
        "penultimate_swap_sec": s["penultimate_swap_sec"],
        "crossing_decoy_exit": s["crossing_decoy_exit"],
        "item_key": s["item_key"],
        "item_short": s["item_short"],
        "target_slot": s["target_slot"],
        "num_customers": s["num_customers"],
        "note_sha256": hashlib.sha256(note_content(seed).encode("utf-8")).hexdigest(),
    }


# ---------------------------------------------------------------- Fast sprite-based CCTV renderer

def _make_person_sprite_base(fill_rgb: tuple[int, int, int], edge_rgb: tuple[int, int, int], is_staff: bool) -> Image.Image:
    """44x44 top-down person facing RIGHT (+x). Rotated smoothly to 24 angles."""
    im = Image.new("RGBA", (44, 44), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Soft floor shadow
    dr.ellipse([8, 9, 36, 39], fill=(0, 0, 0, 34))
    # Extended forearms reaching forward (+x) to hold box
    dr.rounded_rectangle([22, 11, 36, 17], radius=3, fill=fill_rgb + (255,), outline=edge_rgb + (255,), width=1)
    dr.rounded_rectangle([22, 27, 36, 33], radius=3, fill=fill_rgb + (255,), outline=edge_rgb + (255,), width=1)
    # Torso / shoulders oval
    dr.ellipse([9, 8, 31, 36], fill=fill_rgb + (255,), outline=edge_rgb + (255,), width=2)
    if is_staff:
        # Subtle pale-gray reflective vest stripe on shoulders (not warm/brown!)
        dr.rectangle([16, 11, 21, 33], fill=(190, 216, 218, 255))
    # Head (dark hair — clearly distinct from warm tan boxes!)
    dr.ellipse([14, 15, 29, 29], fill=(38, 38, 44, 255), outline=(22, 22, 26, 255), width=2)
    # Subtle hair sheen highlight
    dr.ellipse([17, 17, 23, 21], fill=(64, 66, 74, 255))
    return im


def _make_kraft_box_sprite() -> Image.Image:
    """28x24 RGBA sprite with 24x20 plain brown kraft box + subtle floor shadow. ZERO text/barcodes."""
    im = Image.new("RGBA", (28, 24), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Subtle drop shadow
    dr.rectangle([4, 4, 27, 23], fill=(0, 0, 0, 42))
    # Plain brown kraft cardboard body (warm tan: R-B ~ 118)
    dr.rectangle([2, 2, 25, 21], fill=(204, 152, 86, 255), outline=(124, 84, 38, 255), width=2)
    # Top seam / matte packing tape stripe
    dr.rectangle([4, 10, 23, 13], fill=(232, 206, 154, 255))
    dr.line([(4, 11), (23, 11)], fill=(176, 134, 78, 255), width=1)
    return im


def _make_opened_box_sprite(item_key: str) -> Image.Image:
    """40x36 RGBA sprite of opened kraft box revealing crisp purely visual colored icon inside."""
    im = Image.new("RGBA", (40, 36), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Opened flaps (left, right, top, bottom)
    dr.rectangle([1, 7, 7, 28], fill=(186, 136, 74, 255), outline=(118, 80, 36, 255), width=1)
    dr.rectangle([32, 7, 38, 28], fill=(186, 136, 74, 255), outline=(118, 80, 36, 255), width=1)
    dr.rectangle([7, 1, 32, 6], fill=(194, 144, 80, 255), outline=(118, 80, 36, 255), width=1)
    dr.rectangle([7, 29, 32, 34], fill=(194, 144, 80, 255), outline=(118, 80, 36, 255), width=1)
    # Interior box cavity (bright neutral off-white paper padding so icon pops cleanly!)
    dr.rectangle([7, 6, 32, 29], fill=(240, 240, 238, 255), outline=(116, 78, 34, 255), width=2)

    if item_key == "red_headphones":
        # Vivid crimson over-ear headphones
        dr.arc([11, 9, 28, 26], start=180, end=360, fill=(224, 30, 38, 255), width=3)
        dr.rounded_rectangle([10, 17, 15, 26], radius=2, fill=(228, 34, 42, 255), outline=(136, 16, 22, 255), width=1)
        dr.rounded_rectangle([24, 17, 29, 26], radius=2, fill=(228, 34, 42, 255), outline=(136, 16, 22, 255), width=1)
    elif item_key == "blue_thermos":
        # Vivid royal-blue insulated bottle + silver cap
        dr.rounded_rectangle([14, 12, 25, 27], radius=3, fill=(26, 102, 228, 255), outline=(16, 60, 152, 255), width=1)
        dr.rectangle([16, 8, 23, 12], fill=(196, 206, 218, 255), outline=(92, 102, 114, 255), width=1)
        dr.line([(17, 15), (17, 24)], fill=(116, 176, 255, 255), width=2)
    elif item_key == "green_camera":
        # Vivid emerald compact camera + dark lens + white glint
        dr.rectangle([14, 10, 21, 13], fill=(24, 154, 68, 255))
        dr.rounded_rectangle([10, 12, 29, 26], radius=2, fill=(26, 182, 76, 255), outline=(16, 108, 44, 255), width=1)
        dr.ellipse([15, 14, 24, 24], fill=(34, 44, 42, 255), outline=(218, 238, 224, 255), width=1)
        dr.ellipse([17, 16, 20, 19], fill=(228, 248, 236, 255))
    elif item_key == "yellow_umbrella":
        # Vivid bright-yellow folded umbrella canopy + dark J-handle
        dr.polygon([(11, 21), (20, 8), (28, 21)], fill=(248, 214, 18, 255), outline=(172, 140, 10, 255))
        dr.line([(20, 21), (20, 26)], fill=(48, 52, 58, 255), width=2)
        dr.arc([16, 23, 21, 27], start=0, end=180, fill=(48, 52, 58, 255), width=2)
    return im


def _make_sign_sprite(fonts: dict[str, ImageFont.FreeTypeFont]) -> Image.Image:
    """Hanging overhead sign bar ("核对单号再离店") spanning 70px height over Table 1."""
    sw = SIGN_BOX[2] - SIGN_BOX[0]  # 196
    sh = SIGN_BOX[3] - SIGN_BOX[1]  # 70
    im = Image.new("RGBA", (sw + 6, sh + 8), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Soft drop shadow cast down onto Table 1
    dr.rounded_rectangle([4, 6, sw + 4, sh + 6], radius=5, fill=(0, 0, 0, 62))
    # Main hanging board (cool deep slate-navy, ZERO warm/tan pixels!)
    dr.rounded_rectangle([0, 0, sw - 1, sh - 1], radius=5, fill=(44, 58, 76, 255), outline=(24, 34, 48, 255), width=2)
    # Inner cool-silver trim stripes top & bottom
    dr.rectangle([6, 6, sw - 7, 9], fill=(182, 196, 212, 255))
    dr.rectangle([6, sh - 10, sw - 7, sh - 7], fill=(182, 196, 212, 255))
    # Ceiling suspension brackets at left/right
    dr.ellipse([10, sh // 2 - 4, 18, sh // 2 + 4], fill=(146, 160, 174, 255), outline=(28, 36, 46, 255), width=1)
    dr.ellipse([sw - 19, sh // 2 - 4, sw - 11, sh // 2 + 4], fill=(146, 160, 174, 255), outline=(28, 36, 46, 255), width=1)
    # Crisp Chinese notice text
    txt = "核对单号再离店"
    bb = fonts["cn_18"].getbbox(txt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    dr.text(((sw - tw) // 2 - bb[0], (sh - th) // 2 - bb[1]), txt, fill=(244, 248, 252, 255), font=fonts["cn_18"])
    return im


def _make_osd_badge(sec: int, fonts: dict[str, ImageFont.FreeTypeFont]) -> Image.Image:
    bw, bh = 186, 24
    im = Image.new("RGB", (bw, bh), (38, 44, 54))
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 0, bw - 1, bh - 1], outline=(108, 120, 134), width=1)
    # Small subtle recording indicator (cool cyan-white, not warm)
    dr.ellipse([7, 8, 14, 15], fill=(120, 216, 224))
    dr.text((20, 5), "CAM-03 驿站", fill=(234, 240, 246), font=fonts["cn_12"])
    t_str = f"{sec // 60:02d}:{sec % 60:02d}"
    dr.text((130, 5), t_str, fill=(238, 244, 250), font=fonts["mono_13"])
    return im


class _StationRenderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.fonts = load_fonts()

        # Pre-render 24 rotated sprites per jacket color + staff
        self.n_angles = 24
        self.person_sprites: dict[int, list[Image.Image]] = {}
        for ci, (fc, ec) in enumerate(JACKET_PALETTE):
            base = _make_person_sprite_base(fc, ec, is_staff=False)
            self.person_sprites[ci] = [
                base.rotate(-ang * (360.0 / self.n_angles), resample=Image.Resampling.BILINEAR)
                for ang in range(self.n_angles)
            ]
        staff_base = _make_person_sprite_base(STAFF_JACKET[0], STAFF_JACKET[1], is_staff=True)
        self.staff_sprites = [
            staff_base.rotate(-ang * (360.0 / self.n_angles), resample=Image.Resampling.BILINEAR)
            for ang in range(self.n_angles)
        ]

        self.box_spr = _make_kraft_box_sprite()
        self.open_spr = _make_opened_box_sprite(s["item_key"])
        self.sign_spr = _make_sign_sprite(self.fonts)
        self.osd_badges = [_make_osd_badge(sec, self.fonts) for sec in range(DURATION + 2)]

        # Pre-build padded background + 8 subtle deterministic temporal film-grain variants (ZERO per-frame blend cost!)
        base_bg = self._build_padded_bg()
        self.bg_frames: list[Image.Image] = []
        gw, gh = W + 2 * PAD, H + 2 * PAD
        r_g = rng(s["seed"], "X15_cctv_grain")
        tile_sz = 128
        for k in range(8):
            raw = bytes(128 + int((r_g.random() - 0.5) * 44) for _ in range(tile_sz * tile_sz))
            tile = Image.frombytes("L", (tile_sz, tile_sz), raw).convert("RGB")
            sheet = Image.new("RGB", (gw, gh), (128, 128, 128))
            for yy in range(0, gh, tile_sz):
                for xx in range(0, gw, tile_sz):
                    sheet.paste(tile, (xx, yy))
            self.bg_frames.append(Image.blend(base_bg, sheet, 0.055))

        # Deterministic mild CCTV camera jitter (±1.2px smooth + micro-vibration)
        r_j = rng(s["seed"], "X15_cam_jitter")
        ph1 = r_j.uniform(0.0, 6.28)
        ph2 = r_j.uniform(0.0, 6.28)
        self.jitters: list[tuple[int, int]] = []
        for f in range(N_FRAMES):
            jx = 0.9 * math.sin(f * 0.23 + ph1) + r_j.uniform(-0.35, 0.35)
            jy = 0.85 * math.cos(f * 0.19 + ph2) + r_j.uniform(-0.35, 0.35)
            self.jitters.append((int(round(_clamp(jx, -1.2, 1.2))), int(round(_clamp(jy, -1.2, 1.2)))))

    def _build_padded_bg(self) -> Image.Image:
        gw, gh = W + 2 * PAD, H + 2 * PAD
        img = Image.new("RGB", (gw, gh), (196, 201, 206))
        dr = ImageDraw.Draw(img)

        def ox(x: int) -> int:
            return x + PAD

        def oy(y: int) -> int:
            return y + PAD

        # Realistic subtle CCTV concrete/tile floor texture (cool neutral grays!)
        r_fl = rng(self.s["seed"], "X15_floor")
        for gx in range(0, W, 40):
            for gy in range(0, H, 40):
                dv = r_fl.randint(-4, 4)
                dr.rectangle(
                    [ox(gx), oy(gy), ox(gx + 39), oy(gy + 39)],
                    fill=(196 + dv, 201 + dv, 207 + dv),
                )
        for gx in range(0, W + 1, 40):
            dr.line([(ox(gx), oy(0)), (ox(gx), oy(H))], fill=(180, 185, 192), width=1)
        for gy in range(0, H + 1, 40):
            dr.line([(ox(0), oy(gy)), (ox(W), oy(gy))], fill=(180, 185, 192), width=1)
        # Subtle floor scuff specks
        for _ in range(180):
            sx = r_fl.randint(16, W - 16)
            sy = r_fl.randint(16, H - 16)
            dv = r_fl.randint(-12, 8)
            dr.rectangle([ox(sx), oy(sy), ox(sx + 2), oy(sy + 1)], fill=(192 + dv, 197 + dv, 203 + dv))

        # Outer walls with clean open top/bottom intake doorways
        wall_c = (106, 114, 124)
        dr.rectangle([0, 0, gw - 1, oy(12)], fill=wall_c)
        dr.rectangle([0, oy(H - 12), gw - 1, gh - 1], fill=wall_c)
        dr.rectangle([0, 0, ox(14), gh - 1], fill=wall_c)
        # Open intake aisles on top & bottom walls (x=110..220, x=430..500, x=625..710)
        for ax0, ax1 in ((112, 224), (428, 504), (620, 710)):
            dr.rectangle([ox(ax0), 0, ox(ax1), oy(13)], fill=(178, 184, 192))
            dr.rectangle([ox(ax0), oy(H - 13), ox(ax1), gh - 1], fill=(178, 184, 192))

        # Right wall with 6 exit bays (1号口..6号口)
        dr.rectangle([ox(756), 0, gw - 1, gh - 1], fill=wall_c)
        for idx, (ename, ey) in enumerate(zip(EXIT_NAMES, EXIT_YS)):
            cy = int(round(ey))
            # Recessed doorway bay
            dr.rectangle([ox(752), oy(cy - 25), gw - 1, oy(cy + 25)], fill=(156, 166, 176), outline=(82, 92, 104), width=2)
            # Subtle directional mat stripe
            dr.rectangle([ox(756), oy(cy - 18), ox(796), oy(cy + 18)], fill=(168, 178, 188))
            # Crisp green-teal exit badge plate just left of doorway
            bx0, by0, bx1, by1 = 702, cy - 13, 750, cy + 13
            dr.rounded_rectangle([ox(bx0), oy(by0), ox(bx1), oy(by1)], radius=3, fill=(38, 122, 92), outline=(22, 82, 60), width=1)
            bb = self.fonts["cn_12"].getbbox(ename)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            dr.text(
                (ox(bx0) + (bx1 - bx0 - tw) // 2 - bb[0], oy(by0) + (by1 - by0 - th) // 2 - bb[1]),
                ename, fill=(246, 252, 248), font=self.fonts["cn_12"],
            )

        # Left Pickup Shelf (取件货架)
        sx0, sy0, sx1, sy1 = SHELF_BOX
        dr.rectangle([ox(sx0 + 3), oy(sy0 + 3), ox(sx1 + 3), oy(sy1 + 3)], fill=(160, 166, 174))
        dr.rectangle([ox(sx0), oy(sy0), ox(sx1), oy(sy1)], fill=(154, 164, 176), outline=(88, 98, 110), width=2)
        for sl_y in SHELF_YS:
            yy = int(round(sl_y))
            dr.line([(ox(sx0 + 2), oy(yy + 32)), (ox(sx1 - 2), oy(yy + 32))], fill=(116, 126, 138), width=1)
            dr.rectangle([ox(sx0 + 8), oy(yy - 16), ox(sx1 - 8), oy(yy + 16)], fill=(168, 178, 188), outline=(126, 136, 148), width=1)
        dr.text((ox(sx0 + 8), oy(sy0 - 18)), "取件货架", fill=(68, 76, 86), font=self.fonts["cn_12"])

        # Table 1 (中心拆包台) - cool brushed steel-gray laminate (zero brown!)
        tx0, ty0, tx1, ty1 = TABLE1_BOX
        dr.rounded_rectangle([ox(tx0 + 4), oy(ty0 + 4), ox(tx1 + 4), oy(ty1 + 4)], radius=6, fill=(158, 164, 172))
        dr.rounded_rectangle([ox(tx0), oy(ty0), ox(tx1), oy(ty1)], radius=6, fill=(176, 186, 198), outline=(96, 108, 122), width=2)
        dr.line([(ox(tx0 + 8), oy(260)), (ox(tx1 - 8), oy(260))], fill=(154, 164, 176), width=1)
        dr.text((ox(tx0 + 6), oy(ty0 - 17)), "中心拆包台", fill=(68, 76, 86), font=self.fonts["cn_12"])

        # Bench 2 (打包台2) & Bench 3 (打包台3)
        for label, bbox in (("打包台2", BENCH2_BOX), ("打包台3", BENCH3_BOX)):
            bx0, by0, bx1, by1 = bbox
            dr.rounded_rectangle([ox(bx0 + 3), oy(by0 + 3), ox(bx1 + 3), oy(by1 + 3)], radius=5, fill=(158, 164, 172))
            dr.rounded_rectangle([ox(bx0), oy(by0), ox(bx1), oy(by1)], radius=5, fill=(176, 186, 198), outline=(96, 108, 122), width=2)
            dr.line([(ox(bx0 + 6), oy((by0 + by1) // 2)), (ox(bx1 - 6), oy((by0 + by1) // 2))], fill=(154, 164, 176), width=1)
            dr.text((ox(bx0 + 10), oy(by0 - 16)), label, fill=(68, 76, 86), font=self.fonts["cn_12"])

        return img

    def _pick_person_spr(self, p: _PersonTrack, ux: float, uy: float) -> Image.Image:
        ang = math.degrees(math.atan2(uy, ux)) % 360.0
        idx = int(round(ang / (360.0 / self.n_angles))) % self.n_angles
        if p.is_staff:
            return self.staff_sprites[idx]
        return self.person_sprites[p.color_idx][idx]

    def render_frame(self, f: int) -> Image.Image:
        t = f / FPS
        img = self.bg_frames[(f * 3 + (f // 7)) & 7].copy()

        # 1. Draw all people (customers + staff)
        for p in self.s["people"]:
            ev = p.eval(t)
            if ev is None:
                continue
            px, py, ux, uy = ev
            if -32.0 <= px <= W + 32.0 and -32.0 <= py <= H + 32.0:
                sp = self._pick_person_spr(p, ux, uy)
                img.paste(sp, (int(round(px + PAD - 22)), int(round(py + PAD - 22))), sp)

        # 2. Draw all other kraft boxes
        for b in self.s["other_boxes"]:
            ev = _eval_segs(b["segs"], t)
            if ev is None:
                continue
            bx, by = ev[0], ev[1]
            if -24.0 <= bx <= W + 24.0 and -24.0 <= by <= H + 24.0:
                img.paste(self.box_spr, (int(round(bx + PAD - 14)), int(round(by + PAD - 12))), self.box_spr)

        # 3. Draw Target Box (opened showing purely visual icon during t=0.45..1.35s, then 100% identical plain box!)
        tev = _eval_segs(self.s["target_box"], t)
        if tev is not None:
            tx, ty = tev[0], tev[1]
            if -24.0 <= tx <= W + 24.0 and -24.0 <= ty <= H + 24.0:
                if self.s["t_reveal_0"] <= t <= self.s["t_reveal_1"]:
                    # Smooth reveal: full open icon during t=0.55..1.20s, brief flap transition at edges
                    img.paste(self.open_spr, (int(round(tx + PAD - 20)), int(round(ty + PAD - 18))), self.open_spr)
                else:
                    img.paste(self.box_spr, (int(round(tx + PAD - 14)), int(round(ty + PAD - 12))), self.box_spr)

        # 4. Draw Overhead Hanging Signboard ("核对单号再离店") ON TOP of people & boxes (occluding 70px strip!)
        img.paste(self.sign_spr, (SIGN_BOX[0] + PAD, SIGN_BOX[1] + PAD), self.sign_spr)

        # 5. Apply mild deterministic camera jitter (±1.2px crop)
        jx, jy = self.jitters[f]
        cx0 = PAD + jx
        cy0 = PAD + jy
        out = img.crop((cx0, cy0, cx0 + W, cy0 + H))

        # 6. Overlay clean CCTV timecode OSD badge in top-left corner (fixed in camera frame)
        sec = min(DURATION, f // FPS)
        out.paste(self.osd_badges[sec], (14, 14))
        return out


def render_key_frames(seed: int, indices: list[int]) -> list[Image.Image]:
    r = _StationRenderer(spec(seed))
    return [r.render_frame(i) for i in indices]


def _encode_mp4(out_path: Path, frame_iter) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-an",
        "-threads", "1",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-x264-params", "threads=1:lookahead_threads=1:sliced_threads=0",
        "-bsf:v", "filter_units=remove_types=6",
        "-fflags", "+bitexact", "-flags:v", "+bitexact",
        "-map_metadata", "-1", "-metadata", "encoder=",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for img in frame_iter:
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait(timeout=45)
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed (rc={rc}): {stderr[:400]}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    s = spec(seed)
    write(workdir / NOTE_NAME, note_content(seed))
    renderer = _StationRenderer(s)
    _encode_mp4(workdir / VIDEO_NAME, (renderer.render_frame(f) for f in range(N_FRAMES)))
