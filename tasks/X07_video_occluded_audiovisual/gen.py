"""Generator and constructive ground truth for X07 (video_occluded_audiovisual)."""
from __future__ import annotations

import array
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write

W, H = 854, 480
PAD = 8
CW, CH = W + 2 * PAD, H + 2 * PAD  # 870 x 496 canonical canvas for +/-3px jitter
FPS = 15
DURATION = 26
N_FRAMES = FPS * DURATION  # 390 frames
SR = 16000
N_SAMPLES = SR * DURATION  # 416000 samples

VIDEO_NAME = "分拣监控.mp4"
SOP_NAME = "分拣台操作规范.txt"

# Canonical (un-padded) layout coordinates
LANE_Y = {1: 152, 2: 328}
FLIPPER_BOX = (152, 92, 214, 388)
FLIPPER_MID_X = 183
BRIDGE_BOX = (346, 72, 468, 408)  # 122px opaque solid steel overpass
LASER_X = 548

SHELVES = {
    "A": (688, 82, 838, 216),
    "B": (688, 262, 838, 396),
}
# 4 clean non-overlapping slots per shelf:
#   0: back-top, 1: back-bot, 2: front-bot, 3: front-top
SLOTS = {
    "A": [(804, 124), (804, 182), (730, 182), (730, 124)],
    "B": [(804, 304), (804, 362), (730, 362), (730, 304)],
}
EXIT_BOX = (574, 414, 664, 476)

BOX_W, BOX_H = 48, 36

ID_LETTERS = list("ACDEFGHKMNPRTWXY")
ID_DIGITS = list("234679")

# Audio tone parameters (never disclosed in prompt or SOP)
PASS_FREQ_HZ = 1850.0
REJECT_FREQ_HZ = 260.0
DECOY_TIMES = (1.65, 25.05)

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
        "cn_13": _pick_font(CN_FONT_CANDIDATES, 13),
        "cn_15": _pick_font(CN_FONT_CANDIDATES, 15),
        "cn_17": _pick_font(CN_FONT_CANDIDATES, 17),
        "mono_14": _pick_font(MONO_FONT_CANDIDATES, 14),
        "mono_16": _pick_font(MONO_FONT_CANDIDATES, 16),
        "mono_20": _pick_font(MONO_FONT_CANDIDATES, 20),
    }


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


def _build_pkg_waypoints(
    t_enter: float,
    lane_in: int,
    speed: float,
    dest_shelf: str,
    dest_slot: int | None,
    retract_info: tuple[float, str, int | None] | None = None,
) -> tuple[list[tuple[float, float, float]], float]:
    """Construct piecewise-linear waypoints from left turntable through crossover bridge and laser gate.

    Returns (waypoints, exact_t_gate).
    """
    y_in = float(LANE_Y[lane_in])
    lane_out = 3 - lane_in
    y_out = float(LANE_Y[lane_out])

    t_turn_arr = t_enter + 0.60
    t_turn_dep = t_turn_arr + 1.20  # 1.2s turntable dwell showing tilted ID
    t_flip_exit = t_turn_dep + 1.20  # 76 -> 214 at 115 px/s

    bx0, _, bx1, _ = BRIDGE_BOX
    t_br_in = t_flip_exit + (bx0 - 214.0) / speed
    t_br_out = t_br_in + (bx1 - bx0) / speed
    t_gate = t_br_out + (LASER_X - bx1) / speed
    t_div_start = t_gate + (564.0 - LASER_X) / speed

    wps: list[tuple[float, float, float]] = [
        (t_enter, -24.0, y_in),
        (t_turn_arr, 76.0, y_in),
        (t_turn_dep, 76.0, y_in),
        (t_flip_exit, 214.0, y_in),
        (t_br_in, float(bx0), y_in),
        (t_br_out, float(bx1), y_out),  # 1->2 / 2->1 crossover under solid opaque bridge
        (t_div_start, 564.0, y_out),
    ]

    if dest_shelf == "EXIT":
        t_chute_top = t_div_start + 1.10
        t_chute_out = t_chute_top + 1.35
        wps.extend([
            (t_chute_top, 618.0, 412.0),
            (t_chute_out, 618.0, 518.0),
        ])
        return wps, t_gate

    assert dest_slot is not None
    sx, sy = SLOTS[dest_shelf][dest_slot]
    # Approach shelf via mid-diverter x=636 at target row y so back/front rows never collide
    t_align = t_div_start + 0.85
    t_settle = t_align + (sx - 636.0) / 135.0
    wps.extend([
        (t_align, 636.0, float(sy)),
        (t_settle, float(sx), float(sy)),
    ])

    if retract_info is None:
        wps.append((float(DURATION), float(sx), float(sy)))
    else:
        t_ret_start, ret_dest, ret_slot = retract_info
        wps.append((t_ret_start, float(sx), float(sy)))
        t_pull = t_ret_start + 0.85
        wps.append((t_pull, 624.0, float(sy)))
        if ret_dest == "EXIT":
            t_chute = t_pull + 1.15
            t_out = t_chute + 0.95
            wps.extend([
                (t_chute, 618.0, 412.0),
                (t_out, 618.0, 518.0),
            ])
        else:
            assert ret_slot is not None
            rx, ry = SLOTS[ret_dest][ret_slot]
            t_vert = t_pull + 0.95
            t_land = t_vert + 0.80
            wps.extend([
                (t_vert, 624.0, float(ry)),
                (t_land, float(rx), float(ry)),
                (float(DURATION), float(rx), float(ry)),
            ])

    return wps, t_gate


def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "X07_spec")
    letters = r.sample(ID_LETTERS, 7)
    digits = r.sample(ID_DIGITS, 6) + [r.choice(ID_DIGITS)]
    r.shuffle(digits)
    ids = [f"{a}{b}" for a, b in zip(letters, digits)]
    # Ensure all 7 IDs are strictly unique
    assert len(set(ids)) == 7

    # Randomize lane assignments, shelves, retraction, and abnormal types per seed
    p1_slow_lane = r.choice([1, 2])
    p1_fast_lane = 3 - p1_slow_lane
    p0_shelf = r.choice(["A", "B"])
    p1_shelf = "B" if p0_shelf == "A" else "A"

    p2_slow_lane = r.choice([1, 2])
    p2_fast_lane = 3 - p2_slow_lane
    reject_shelf = r.choice(["A", "B"])
    miss_shelf = "B" if reject_shelf == "A" else "A"

    retract_orig = r.choice(["A", "B"])
    retract_other = "B" if retract_orig == "A" else "A"
    retract_dest = r.choice([retract_other, "EXIT"])

    p4_lane = r.choice([1, 2])
    p5_lane = 3 - p4_lane
    p5_shelf = r.choice(["A", "B"])
    p6_lane = r.choice([1, 2])
    p6_status = r.choice(["REJECT", "MISS"])

    tilts = [r.choice([-7, 7]) for _ in range(7)]

    # Build all 7 packages with 2 guaranteed under-bridge overtaking pairs:
    # Pair 1: Pkg 0 (SLOW 70) enters bridge BEFORE Pkg 1 (FAST 175), Pkg 1 exits BEFORE Pkg 0!
    # Pair 2: Pkg 2 (SLOW 70, REJECT) enters bridge BEFORE Pkg 3 (FAST 175, PASS+RETRACT), Pkg 3 exits BEFORE Pkg 2!
    raw_defs = [
        # (idx, t_enter, lane_in, speed, status, dest_shelf, dest_slot, retract_info, role)
        (0, 0.40, p1_slow_lane, 70.0, "PASS", p0_shelf, 0, None, "pair1_slow_pass"),
        (1, 1.95, p1_fast_lane, 175.0, "PASS", p1_shelf, 0, None, "pair1_fast_pass"),
        (2, 5.60, p2_slow_lane, 70.0, "REJECT", reject_shelf, 1, None, "pair2_slow_reject_on_shelf"),
        (
            3, 7.15, p2_fast_lane, 175.0, "PASS", retract_orig, 3,
            (22.10, retract_dest, 3 if retract_dest != "EXIT" else None),
            "pair2_fast_pass_retracted",
        ),
        (4, 10.20, p4_lane, 114.0, "MISS", miss_shelf, 1, None, "miss_on_shelf"),
        (5, 12.80, p5_lane, 152.0, "PASS", p5_shelf, 2, None, "stay_pass"),
        (6, 15.20, p6_lane, 132.0, p6_status, "EXIT", None, None, "abnormal_exit"),
    ]

    tracks: list[dict[str, Any]] = []
    for idx, t_ent, lane_in, spd, status, ds, dslot, ret_inf, role in raw_defs:
        wps, t_gate = _build_pkg_waypoints(t_ent, lane_in, spd, ds, dslot, ret_inf)
        final_shelf = ret_inf[1] if ret_inf is not None else ds
        tracks.append({
            "idx": idx,
            "id": ids[idx],
            "tilt": tilts[idx],
            "lane_in": lane_in,
            "lane_out": 3 - lane_in,
            "speed": spd,
            "status": status,  # "PASS" | "REJECT" | "MISS"
            "init_shelf": ds,
            "final_shelf": final_shelf,  # "A" | "B" | "EXIT"
            "t_gate": round(t_gate, 4),
            "role": role,
            "wps": wps,
        })

    # Verify laser-crossing time separation >= 1.15s for unambiguous audio sync
    gate_times = sorted(tr["t_gate"] for tr in tracks)
    for a, b in zip(gate_times, gate_times[1:]):
        if b - a < 1.15:
            raise RuntimeError(f"seed={seed}: laser crossings too close ({a:.2f} vs {b:.2f})")

    # Verify no two visible boxes ever overlap anywhere outside the opaque bridge
    bx0, _, bx1, _ = BRIDGE_BOX
    min_sep = 1e9
    for f in range(N_FRAMES):
        t = f / FPS
        pts = []
        for tr in tracks:
            p = _eval_waypoints(tr["wps"], t)
            if p is not None and 0 <= p[0] <= W and 0 <= p[1] <= H:
                if not (bx0 + 18 <= p[0] <= bx1 - 18):
                    pts.append(p)
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                if d < min_sep:
                    min_sep = d
    if min_sep < 52.0:
        raise RuntimeError(f"seed={seed}: boxes too close (min_sep={min_sep:.1f}px)")

    # Deterministic jitter & brightness parameters
    jitter_phases = [r.uniform(0, 2 * math.pi) for _ in range(4)]
    bright_phases = [r.uniform(0, 2 * math.pi) for _ in range(2)]
    worker_phases = [r.uniform(0, 2 * math.pi) for _ in range(2)]

    # Ground-truth answers
    a_qualified = sorted(tr["id"] for tr in tracks if tr["final_shelf"] == "A" and tr["status"] == "PASS")
    b_qualified = sorted(tr["id"] for tr in tracks if tr["final_shelf"] == "B" and tr["status"] == "PASS")
    abnormal = sorted(tr["id"] for tr in tracks if tr["status"] in ("REJECT", "MISS"))

    return {
        "seed": seed,
        "tracks": tracks,
        "retract_orig": retract_orig,
        "retract_dest": retract_dest,
        "jitter_phases": jitter_phases,
        "bright_phases": bright_phases,
        "worker_phases": worker_phases,
        "a_qualified": a_qualified,
        "b_qualified": b_qualified,
        "abnormal": abnormal,
        "min_sep": round(min_sep, 1),
    }


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    return {
        "a_qualified": s["a_qualified"],
        "b_qualified": s["b_qualified"],
        "abnormal": s["abnormal"],
        "tracks": [
            {
                "id": tr["id"],
                "status": tr["status"],
                "init_shelf": tr["init_shelf"],
                "final_shelf": tr["final_shelf"],
                "t_gate": tr["t_gate"],
            }
            for tr in s["tracks"]
        ],
    }


def sop_content(seed: int) -> str:
    r = rng(seed, "X07_sop")
    shift_no = r.choice(["S-02", "S-04", "S-07", "S-09"])
    supervisor = r.choice(["陆明川", "韩思远", "沈知衡", "许嘉宁"])
    lines = [
        "西区分拣台作业与验收规范",
        "========================",
        f"班次编号：{shift_no}　　值班主管：{supervisor}",
        "",
        "一、分拣流程",
        "1. 包裹由左侧入口进入扫码转盘短暂停留展示面单编号，随后进入翻面封箱区，封箱后所有包裹外观统一。",
        "2. 包裹经过中段输送通道进入右侧光电感应区，再按分拣结果送往 A区货架、B区货架 或下方退件口。",
        "",
        "二、扫码结果判定标准（以现场音频提示为准）",
        "包裹经过光电感应线时自动触发条码扫描，界面无文字结果提示，以同步提示音区分结果：",
        "  - 清脆双滴声：扫码通过（合格件）",
        "  - 低沉单长蜂鸣：条码异常（拒收件）",
        "  - 无提示音（仅有正常传送带运行声）：漏扫（待查件）",
        "",
        "三、入库与异常统计口径",
        "1. 拒收件与漏扫件统称为“异常包裹”。即使因分流延迟被推入 A区或 B区货架，也不计入对应货架的合格包裹。",
        "2. 扫码通过但中途被撤出并送离至退件口的包裹，不计入 A区/B区合格包裹，也不算异常包裹。",
        "3. 最终归属位置以监控录像结束时的实际停放位置为准（包裹须完全位于货架框内才算停在货架上）。",
    ]
    return "\n".join(lines) + "\n"


def _jitter_at(s: dict[str, Any], f: int) -> tuple[int, int]:
    p1, p2, p3, p4 = s["jitter_phases"]
    jx = int(round(2.2 * math.sin(2.0 * math.pi * f / 23.0 + p1) + 0.8 * math.cos(2.0 * math.pi * f / 7.0 + p2)))
    jy = int(round(2.0 * math.cos(2.0 * math.pi * f / 29.0 + p3) + 0.8 * math.sin(2.0 * math.pi * f / 11.0 + p4)))
    return max(-3, min(3, jx)), max(-3, min(3, jy))


def _bright_scale_at(s: dict[str, Any], f: int) -> float:
    b1, b2 = s["bright_phases"]
    return 1.0 + 0.065 * math.sin(2.0 * math.pi * f / 41.0 + b1) + 0.025 * math.cos(2.0 * math.pi * f / 17.0 + b2)


def _worker_positions(s: dict[str, Any], t: float) -> list[tuple[float, float, int]]:
    """Two patrol workers in khaki coveralls moving in top and bottom walkways (never overlapping conveyor)."""
    wp1, wp2 = s["worker_phases"]
    # Worker 1: top walkway y=36, oscillates smoothly across x in [72..780]
    u1 = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t / 13.5) + wp1)
    v1 = math.sin(2.0 * math.pi * (t / 13.5) + wp1)
    x1 = 72.0 + u1 * 708.0
    dir1 = 1 if v1 >= 0 else -1

    # Worker 2: bottom-left walkway y=444, oscillates across x in [70..495] (stays clear of EXIT_BOX x>=574)
    u2 = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t / 11.2) + wp2)
    v2 = math.sin(2.0 * math.pi * (t / 11.2) + wp2)
    x2 = 70.0 + u2 * 425.0
    dir2 = 1 if v2 >= 0 else -1

    return [(x1, 36.0, dir1), (x2, 444.0, dir2)]


# ---------------------------------------------------------------- Audio synthesis

def synthesize_audio_pcm(s: dict[str, Any]) -> bytes:
    """Fast deterministic 16kHz mono s16le PCM synthesis (< 0.05s)."""
    r = rng(s["seed"], "X07_audio")
    # Build 1-second seamless ambient conveyor hum + subtle filtered mechanical noise
    base_1s = [0] * SR
    prev_n = 0.0
    for i in range(SR):
        t = i / SR
        hum = 560.0 * math.sin(2.0 * math.pi * 72.0 * t) + 260.0 * math.sin(2.0 * math.pi * 144.0 * t)
        # Low-passed pink-ish noise
        wn = r.uniform(-1.0, 1.0)
        prev_n = 0.85 * prev_n + 0.15 * wn
        base_1s[i] = int(hum + 420.0 * prev_n)

    buf = array.array("h", base_1s * DURATION)

    def add_tone(t_start: float, dur: float, freq: float, amp: float, harm2: float = 0.0) -> None:
        i0 = max(0, int(round(t_start * SR)))
        n = int(round(dur * SR))
        i1 = min(N_SAMPLES, i0 + n)
        ramp = max(1, int(0.006 * SR))
        w1 = 2.0 * math.pi * freq / SR
        w2 = 2.0 * w1
        for k in range(i0, i1):
            rel = k - i0
            rem = i1 - 1 - k
            env = 1.0
            if rel < ramp:
                env = 0.5 * (1.0 - math.cos(math.pi * rel / ramp))
            elif rem < ramp:
                env = 0.5 * (1.0 - math.cos(math.pi * rem / ramp))
            val = amp * env * (math.sin(w1 * rel) + harm2 * math.sin(w2 * rel))
            tot = buf[k] + int(val)
            buf[k] = 32767 if tot > 32767 else (-32767 if tot < -32767 else tot)

    # 2 decoy ambient warehouse clanks far from any laser crossing
    for dt_clank in DECOY_TIMES:
        i0 = max(0, int(round(dt_clank * SR)))
        n = int(0.13 * SR)
        for k in range(i0, min(N_SAMPLES, i0 + n)):
            rel = k - i0
            decay = math.exp(-rel / (0.032 * SR))
            sig = 4800.0 * decay * (
                0.55 * math.sin(2.0 * math.pi * 430.0 * rel / SR)
                + 0.35 * math.sin(2.0 * math.pi * 645.0 * rel / SR)
                + 0.30 * r.uniform(-1.0, 1.0)
            )
            tot = buf[k] + int(sig)
            buf[k] = 32767 if tot > 32767 else (-32767 if tot < -32767 else tot)

    # Synchronized gate audio events
    for tr in s["tracks"]:
        tg = tr["t_gate"]
        st = tr["status"]
        if st == "PASS":
            # Crisp double-beep (1850 Hz)
            add_tone(tg + 0.02, 0.08, PASS_FREQ_HZ, 13200.0, harm2=0.08)
            add_tone(tg + 0.16, 0.08, PASS_FREQ_HZ, 13200.0, harm2=0.08)
        elif st == "REJECT":
            # Low sustained buzzer (260 Hz + 520 Hz harmonic)
            add_tone(tg + 0.02, 0.42, REJECT_FREQ_HZ, 11800.0, harm2=0.38)
        # MISS -> silence (ambient conveyor sound only)

    return buf.tobytes()


# ---------------------------------------------------------------- Video rendering

def _make_blank_box() -> Image.Image:
    im = Image.new("RGB", (BOX_W, BOX_H), (182, 126, 70))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, BOX_W - 1, BOX_H - 1], outline=(104, 64, 30), width=2)
    # Center kraft packing tape strip + inner seam
    d.rectangle([BOX_W // 2 - 4, 2, BOX_W // 2 + 4, BOX_H - 3], fill=(216, 168, 112))
    d.line([(BOX_W // 2, 2), (BOX_W // 2, BOX_H - 3)], fill=(154, 102, 54), width=1)
    # Subtle cardboard corrugation shading at bottom edge
    d.line([(2, BOX_H - 3), (BOX_W - 3, BOX_H - 3)], fill=(146, 94, 48), width=1)
    return im


def _make_labeled_box(code: str, tilt_deg: int, font_mono) -> Image.Image:
    im = _make_blank_box().convert("RGBA")
    # Crisp white shipping label rendered cleanly then tilted by +/-7 deg
    lw, lh = 38, 26
    lbl = Image.new("RGBA", (lw, lh), (255, 255, 255, 255))
    dl = ImageDraw.Draw(lbl)
    dl.rectangle([0, 0, lw - 1, lh - 1], outline=(78, 88, 102, 255), width=1)
    bb = font_mono.getbbox(code)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (lw - tw) // 2 - bb[0]
    ty = (lh - th) // 2 - bb[1]
    dl.text((tx, ty), code, fill=(14, 20, 34, 255), font=font_mono)
    rot = lbl.rotate(tilt_deg, resample=Image.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
    px = (BOX_W - rot.width) // 2
    py = (BOX_H - rot.height) // 2
    im.alpha_composite(rot, (px, py))
    return im.convert("RGB")


def _make_worker_sprite(direction: int, with_cart: bool) -> Image.Image:
    """Top-down khaki/brown patrol worker (+ optional brown utility cart) — breaks RGB brown masks!"""
    w, h = (78, 34) if with_cart else (36, 32)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # Khaki/cardboard-toned work coveralls (intentionally similar RGB to boxes!)
    khaki = (176, 124, 72, 255)
    khaki_dark = (122, 80, 42, 255)
    body_x = 18 if (not with_cart or direction >= 0) else w - 18
    cy = h // 2
    # Oval shoulders/torso
    d.ellipse([body_x - 11, cy - 13, body_x + 11, cy + 13], fill=khaki, outline=khaki_dark, width=2)
    # Swinging arms
    arm_x = body_x + (11 if direction >= 0 else -11)
    d.ellipse([arm_x - 5, cy - 10, arm_x + 5, cy - 3], fill=khaki, outline=khaki_dark, width=1)
    d.ellipse([arm_x - 5, cy + 3, arm_x + 5, cy + 10], fill=khaki, outline=khaki_dark, width=1)
    # Hardhat / head circle
    d.ellipse([body_x - 7, cy - 7, body_x + 7, cy + 7], fill=(230, 186, 56, 255), outline=(92, 68, 22, 255), width=2)
    if with_cart:
        cx0 = body_x + 16 if direction >= 0 else 4
        cx1 = cx0 + 38
        # Metal trolley frame carrying a brown crate
        d.rectangle([cx0, cy - 12, cx1, cy + 12], fill=(168, 118, 68, 255), outline=(88, 60, 32, 255), width=2)
        d.line([(cx0 + 4, cy), (cx1 - 4, cy)], fill=(208, 160, 108, 255), width=2)
        hx = cx0 - 4 if direction >= 0 else cx1 + 4
        d.line([(hx, cy - 9), (hx, cy + 9)], fill=(65, 74, 86, 255), width=2)
    return im


def _make_flipper_hood(fonts: dict) -> Image.Image:
    fw = FLIPPER_BOX[2] - FLIPPER_BOX[0]
    fh = FLIPPER_BOX[3] - FLIPPER_BOX[1]
    im = Image.new("RGB", (fw, fh), (56, 66, 80))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, fw - 1, fh - 1], outline=(28, 36, 48), width=2)
    for sx in range(2, fw - 2, 12):
        d.rectangle([sx, 2, min(fw - 3, sx + 5), 8], fill=(230, 174, 24))
        d.rectangle([sx, fh - 9, min(fw - 3, sx + 5), fh - 3], fill=(230, 174, 24))
    for idx, ch in enumerate("封箱翻面区"):
        d.text((fw // 2 - 8, 64 + idx * 36), ch, fill=(236, 242, 248), font=fonts["cn_17"])
    return im


def _draw_thick_arrow(d: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
    d.line([(x0, y0), (x1, y1)], fill=color, width=5)
    ang = math.atan2(y1 - y0, x1 - x0)
    head = 13.0
    p1 = (x1 - head * math.cos(ang - 0.45), y1 - head * math.sin(ang - 0.45))
    p2 = (x1 - head * math.cos(ang + 0.45), y1 - head * math.sin(ang + 0.45))
    d.polygon([(x1, y1), p1, p2], fill=color)


def _make_bridge_roof(fonts: dict) -> Image.Image:
    bw = BRIDGE_BOX[2] - BRIDGE_BOX[0]
    bh = BRIDGE_BOX[3] - BRIDGE_BOX[1]
    im = Image.new("RGB", (bw, bh), (44, 52, 64))
    d = ImageDraw.Draw(im)
    # Outer riveted steel girder frame
    d.rectangle([0, 0, bw - 1, bh - 1], outline=(22, 28, 36), width=3)
    d.rectangle([4, 14, bw - 5, bh - 15], fill=(52, 62, 76), outline=(82, 96, 114), width=1)
    # High-contrast top & bottom yellow-black hazard bars (also serve as natural rigid registration landmarks)
    for sx in range(3, bw - 3, 14):
        d.rectangle([sx, 3, min(bw - 4, sx + 7), 12], fill=(242, 192, 28))
        d.rectangle([sx, bh - 13, min(bw - 4, sx + 7), bh - 4], fill=(242, 192, 28))
    # Rivet bolts at corners
    for rx in (10, bw - 11):
        for ry in (22, bh - 23):
            d.ellipse([rx - 3, ry - 3, rx + 3, ry + 3], fill=(160, 174, 192))

    # Crisp industrial header stencil
    d.text((14, 22), "交叉导流天桥", fill=(246, 250, 255), font=fonts["cn_15"])

    # Clear crossover guide arrows: Lane 1 (y=152-72=80) -> Lane 2 (y=328-72=256) and Lane 2 -> Lane 1
    y1 = LANE_Y[1] - BRIDGE_BOX[1]  # 80
    y2 = LANE_Y[2] - BRIDGE_BOX[1]  # 256
    _draw_thick_arrow(d, 16, y1, bw - 16, y2, (250, 204, 21))   # 1 -> 2 bright gold
    _draw_thick_arrow(d, 16, y2, bw - 16, y1, (103, 232, 249))  # 2 -> 1 bright cyan

    # Bold lane badges & explicit crossover text on deck
    d.rectangle([6, y1 - 11, 22, y1 + 11], fill=(250, 204, 21))
    d.text((10, y1 - 8), "1", fill=(18, 24, 34), font=fonts["mono_14"])
    d.rectangle([bw - 23, y2 - 11, bw - 7, y2 + 11], fill=(250, 204, 21))
    d.text((bw - 19, y2 - 8), "2", fill=(18, 24, 34), font=fonts["mono_14"])

    d.rectangle([6, y2 - 11, 22, y2 + 11], fill=(103, 232, 249))
    d.text((10, y2 - 8), "2", fill=(18, 24, 34), font=fonts["mono_14"])
    d.rectangle([bw - 23, y1 - 11, bw - 7, y1 + 11], fill=(103, 232, 249))
    d.text((bw - 19, y1 - 8), "1", fill=(18, 24, 34), font=fonts["mono_14"])

    d.rectangle([10, bh - 44, bw - 10, bh - 20], fill=(30, 38, 48), outline=(148, 163, 184), width=1)
    lbl_txt = "1->2 / 2->1"
    bb_l = fonts["mono_14"].getbbox(lbl_txt)
    lw_t = bb_l[2] - bb_l[0]
    lh_t = bb_l[3] - bb_l[1]
    d.text(((bw - lw_t) // 2 - bb_l[0], bh - 32 - lh_t // 2 - bb_l[1]), lbl_txt, fill=(248, 250, 252), font=fonts["mono_14"])
    return im


class _Renderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.fonts = load_fonts()
        self.base_bg = self._build_base_bg()
        self.flipper_hood = _make_flipper_hood(self.fonts)
        self.bridge_roof = _make_bridge_roof(self.fonts)
        self.blank_box = _make_blank_box()
        self.labeled_boxes = {
            tr["id"]: _make_labeled_box(tr["id"], tr["tilt"], self.fonts["mono_20"])
            for tr in s["tracks"]
        }
        self.worker_top_r = _make_worker_sprite(1, with_cart=False)
        self.worker_top_l = _make_worker_sprite(-1, with_cart=False)
        self.worker_bot_r = _make_worker_sprite(1, with_cart=True)
        self.worker_bot_l = _make_worker_sprite(-1, with_cart=True)

    def _build_base_bg(self) -> Image.Image:
        r = rng(self.s["seed"], "X07_bg_tex")
        img = Image.new("RGB", (CW, CH), (176, 170, 160))
        d = ImageDraw.Draw(img)

        # Textured warehouse wood/concrete floor planks & tile seams
        for y in range(0, CH, 24):
            tone = r.randint(-9, 9)
            c = (172 + tone, 164 + tone, 150 + tone)
            d.rectangle([0, y, CW, y + 23], fill=c)
            d.line([(0, y), (CW, y)], fill=(148, 140, 128), width=1)
        for x in range(0, CW, 44):
            d.line([(x, 0), (x, CH)], fill=(154, 146, 134), width=1)

        # Warm brown/tan floor scuffs & grime patches (breaks naive brown RGB thresholding!)
        for _ in range(42):
            sx = r.randint(10, CW - 40)
            sy = r.randint(10, CH - 30)
            sw = r.randint(24, 68)
            sh = r.randint(14, 42)
            col = (r.randint(158, 186), r.randint(120, 144), r.randint(78, 102))
            d.ellipse([sx, sy, sx + sw, sy + sh], fill=col)

        # Diagonal ceiling-truss shadow bands across warehouse
        overlay = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
        do = ImageDraw.Draw(overlay)
        for offset in range(-200, CW + 200, 145):
            do.polygon(
                [(offset, 0), (offset + 44, 0), (offset - 96, CH), (offset - 140, CH)],
                fill=(26, 30, 38, 28),
            )
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        d = ImageDraw.Draw(img)

        # Top & bottom pedestrian patrol walkways (dashed yellow aisle borders)
        d.rectangle([0, 0, CW, PAD + 64], fill=(152, 148, 142))
        d.rectangle([0, PAD + 414, CW, CH], fill=(152, 148, 142))
        for wx in range(10, CW, 26):
            d.line([(wx, PAD + 64), (wx + 14, PAD + 64)], fill=(216, 178, 48), width=2)
            d.line([(wx, PAD + 414), (wx + 14, PAD + 414)], fill=(216, 178, 48), width=2)

        # Stationary brown wooden pallet stacks in far bottom-right / top-left corners (static brown distractors!)
        for px, py in ((PAD + 742, PAD + 426), (PAD + 792, PAD + 426)):
            d.rectangle([px, py, px + 42, py + 32], fill=(178, 124, 70), outline=(96, 60, 28), width=2)
            d.line([(px + 2, py + 11), (px + 40, py + 11)], fill=(120, 76, 38), width=2)
            d.line([(px + 2, py + 22), (px + 40, py + 22)], fill=(120, 76, 38), width=2)

        # Two industrial dark-slate roller conveyor belts (Lane 1 & Lane 2)
        for lane_id, ly in LANE_Y.items():
            cy = PAD + ly
            d.rectangle([PAD, cy - 28, PAD + 566, cy + 28], fill=(82, 90, 102), outline=(44, 50, 58), width=2)
            for rx in range(PAD + 8, PAD + 562, 14):
                d.line([(rx, cy - 25), (rx, cy + 25)], fill=(98, 108, 122), width=2)
            # Lane badges near bridge entry & exit
            d.text((PAD + 322, cy - 9), str(lane_id), fill=(242, 206, 62), font=self.fonts["mono_16"])
            d.text((PAD + 478, cy - 9), str(lane_id), fill=(242, 206, 62), font=self.fonts["mono_16"])

        # Left turntable zone frame
        d.rectangle([PAD + 18, PAD + 88, PAD + 144, PAD + 392], outline=(62, 74, 90), width=2)
        d.text((PAD + 36, PAD + 94), "入口转盘区", fill=(36, 46, 60), font=self.fonts["cn_15"])
        for ly in LANE_Y.values():
            cx, cy = PAD + 76, PAD + ly
            d.ellipse([cx - 32, cy - 28, cx + 32, cy + 28], fill=(104, 114, 128), outline=(212, 220, 230), width=2)

        # Diverter zone label
        d.rectangle([PAD + 564, PAD + 84, PAD + 680, PAD + 396], outline=(112, 122, 134), width=1)
        d.text((PAD + 592, PAD + 92), "分流区", fill=(48, 56, 68), font=self.fonts["cn_15"])

        # Shelves A and B
        shelf_styles = {
            "A": ((186, 224, 198), (22, 122, 62)),
            "B": ((186, 208, 236), (26, 78, 196)),
        }
        for name, (x0, y0, x1, y1) in SHELVES.items():
            fc, ec = shelf_styles[name]
            d.rectangle([PAD + x0, PAD + y0, PAD + x1, PAD + y1], fill=fc, outline=ec, width=3)
            d.text((PAD + x0 + 8, PAD + y0 + 5), f"{name}区货架", fill=ec, font=self.fonts["cn_15"])

        # Bottom return chute (退件口)
        ex0, ey0, ex1, ey1 = EXIT_BOX
        d.rectangle([PAD + ex0, PAD + ey0, PAD + ex1, PAD + ey1], fill=(176, 206, 214), outline=(16, 112, 106), width=2)
        d.text((PAD + ex0 + 12, PAD + ey0 + 20), "↓ 退件口", fill=(14, 96, 92), font=self.fonts["cn_15"])

        # Photoelectric sensor posts at LASER_X
        lx = PAD + LASER_X
        d.rectangle([lx - 7, PAD + 82, lx + 7, PAD + 96], fill=(42, 48, 58), outline=(180, 190, 204), width=1)
        d.rectangle([lx - 7, PAD + 384, lx + 7, PAD + 398], fill=(42, 48, 58), outline=(180, 190, 204), width=1)

        return img

    def render_frame(self, f: int) -> Image.Image:
        img = self.base_bg.copy()
        t = f / FPS

        # Draw patrolling khaki workers in top & bottom aisles
        w_pos = _worker_positions(self.s, t)
        for idx, (wx, wy, wdir) in enumerate(w_pos):
            if idx == 0:
                sp = self.worker_top_r if wdir >= 0 else self.worker_top_l
            else:
                sp = self.worker_bot_r if wdir >= 0 else self.worker_bot_l
            px = int(round(PAD + wx - sp.width / 2))
            py = int(round(PAD + wy - sp.height / 2))
            img.paste(sp, (px, py), sp)

        # Draw packages (underneath flipper hood & overpass bridge!)
        laser_triggered = False
        for tr in self.s["tracks"]:
            pos = _eval_waypoints(tr["wps"], t)
            if pos is None:
                continue
            cx, cy = pos
            if abs(cx - LASER_X) <= 18.0 and 90.0 <= cy <= 390.0:
                laser_triggered = True
            x0 = int(round(PAD + cx - BOX_W / 2))
            y0 = int(round(PAD + cy - BOX_H / 2))
            if x0 + BOX_W < 0 or x0 >= CW or y0 + BOX_H < 0 or y0 >= CH:
                continue
            sprite = self.labeled_boxes[tr["id"]] if cx < FLIPPER_MID_X else self.blank_box
            img.paste(sprite, (x0, y0))

        # Overlay opaque flipper hood & solid steel crossover overpass (100% physical occlusion!)
        img.paste(self.flipper_hood, (PAD + FLIPPER_BOX[0], PAD + FLIPPER_BOX[1]))
        img.paste(self.bridge_roof, (PAD + BRIDGE_BOX[0], PAD + BRIDGE_BOX[1]))

        # Draw photoelectric laser beam & LED indicators (identical flash for PASS/REJECT/MISS!)
        d = ImageDraw.Draw(img)
        lx = PAD + LASER_X
        if laser_triggered:
            d.line([(lx, PAD + 96), (lx, PAD + 384)], fill=(255, 48, 48), width=3)
            d.ellipse([lx - 4, PAD + 85, lx + 4, PAD + 93], fill=(255, 200, 42))
            d.ellipse([lx - 4, PAD + 387, lx + 4, PAD + 395], fill=(255, 200, 42))
        else:
            d.line([(lx, PAD + 96), (lx, PAD + 384)], fill=(195, 58, 58), width=1)
            d.ellipse([lx - 3, PAD + 86, lx + 3, PAD + 92], fill=(110, 42, 42))
            d.ellipse([lx - 3, PAD + 388, lx + 3, PAD + 394], fill=(110, 42, 42))

        # Apply deterministic camera pan/jitter (+/-3px crop from 870x496 -> 854x480)
        jx, jy = _jitter_at(self.s, f)
        crop = img.crop((PAD + jx, PAD + jy, PAD + jx + W, PAD + jy + H))

        # Apply subtle deterministic fluorescent lighting brightness flicker via fast LUT
        bs = _bright_scale_at(self.s, f)
        lut = [min(255, max(0, int(round(i * bs)))) for i in range(256)] * 3
        return crop.point(lut)


def render_frames(seed: int, frame_indices: list[int]) -> list[Image.Image]:
    s = spec(seed)
    r = _Renderer(s)
    return [r.render_frame(fi) for fi in frame_indices]


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    s = spec(seed)
    write(workdir / SOP_NAME, sop_content(seed))

    out_mp4 = workdir / VIDEO_NAME
    renderer = _Renderer(s)
    pcm_bytes = synthesize_audio_pcm(s)

    with tempfile.TemporaryDirectory() as td:
        pcm_path = Path(td) / "audio.pcm"
        pcm_path.write_bytes(pcm_bytes)

        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
            "-i", "pipe:0",
            "-f", "s16le", "-ar", str(SR), "-ac", "1",
            "-i", str(pcm_path),
            "-threads", "1",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "29",
            "-pix_fmt", "yuv420p",
            "-x264-params", "threads=1:lookahead_threads=1:sliced_threads=0",
            "-bsf:v", "filter_units=remove_types=6",
            "-c:a", "aac", "-b:a", "64k", "-ar", str(SR), "-ac", "1",
            "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-map_metadata", "-1", "-metadata", "encoder=",
            "-movflags", "+faststart",
            "-shortest",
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
