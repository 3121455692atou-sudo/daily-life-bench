"""Generator and constructive ground truth for X11 (video_carousel_icon_chaos).

Pure Python 3.10+ stdlib + PIL + ffmpeg. 100% deterministic for any seed.
"""
from __future__ import annotations

import array
import math
import os
import queue
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import rng, write

W, H = 854, 480
PAD_X, PAD_Y = 18, 12
CW, CH = W + 2 * PAD_X, H + 2 * PAD_Y  # 890 x 504 canonical canvas
FPS = 15
DURATION = 28
N_FRAMES = FPS * DURATION  # 420 frames
SR = 16000
N_SAMPLES = SR * DURATION  # 448000 samples

VIDEO_NAME = "打包工位监控.mp4"
SOP_NAME = "工位说明.txt"

ITEMS = ("红苹果", "蓝水瓶", "黄积木", "绿药盒")

# Canonical (0..W, 0..H) workstation geometry
TCX, TCY = 340.0, 240.0
R_OUTER = 130.0
R_DISC = 122.0
R_SLOT = 72.0
BOX_SIZE = 38

LOAD_X = 132.0
HOOD_BOX = (476, 192, 588, 288)  # 112px opaque sealing/inspection hood
HOOD_EXIT_X = 596.0

BINS = {
    "华东": (668, 40, 822, 162),
    "华南": (668, 178, 822, 300),
    "退回": (668, 316, 822, 438),
}

BIN_SLOTS = {
    "华东": [
        (696, 88), (745, 88), (794, 88),
        (696, 134), (745, 134), (794, 134),
    ],
    "华南": [
        (696, 226), (745, 226), (794, 226),
        (696, 272), (745, 272), (794, 272),
    ],
    "退回": [
        (696, 376), (745, 376), (794, 376),
    ],
}

PASS_FREQ_HZ = 1700.0
REJECT_FREQ_HZ = 260.0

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


def _pick_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in CN_FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def sop_content(seed: int) -> str:
    _ = seed
    return (
        "1. 8 个空纸箱依次经左侧装货口装入物品并合盖，随后上中央旋转转盘流转并经质检位后进入右侧封箱检测罩。\n"
        "2. 物品共 4 种：红苹果、蓝水瓶、黄积木、绿药盒（封盖后的纸箱外观一致，箱体表面无文字编号）。\n"
        "3. 纸箱离开封箱检测罩时，检测仪正常通过发出清脆高音短提示，封箱不合格发出低沉长蜂鸣。\n"
        "4. 检测仪判定的封箱不合格品即使后续被机械臂推入华东或华南发货框，也不计入对应发货框的合格品数量，应计入不合格/退回总数。\n"
        "5. 被机械臂直接推入质检退回框的纸箱同样计入不合格/退回总数。\n"
    )


def _rot_frames(deg: int) -> int:
    ad = abs(deg)
    if ad <= 90:
        return 8
    if ad <= 180:
        return 13
    return 19  # 270 deg


def _ease_in_out(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _bay_at_station(theta_deg: int, station_deg: int) -> int:
    """Return physical bay index (0..3) currently positioned at station_deg (0=E,90=S,180=W,270=N)."""
    step = (station_deg - theta_deg) // 90
    return step % 4


def _simulate_plan(
    r,
    init_items: list[str],
    swap_cycle: int,
    swap_dir: int,
    swap_sub1: int,
    steady_rots: list[int],
    phase1_dirs: list[int],
    drain_dirs: list[int],
    n_arm_rejects: int,
) -> dict[str, Any] | None:
    """Build deterministic frame-by-frame turntable schedule and box trajectories."""
    theta_by_frame = [0.0] * N_FRAMES
    cur_theta = 0
    # slots[bay] = box_id or None; bay 0=0deg(E), 1=90deg(S), 2=180deg(W), 3=270deg(N) at theta=0
    slots: list[int | None] = [None, None, None, None]

    # Track per-box lifecycle records
    boxes: list[dict[str, Any]] = [
        {
            "id": i,
            "init_item": init_items[i],
            "final_item": init_items[i],
            "swapped": False,
            "f_load_start": -1,
            "f_open_start": -1,
            "f_open_end": -1,
            "f_on_table": -1,
            "bay": -1,
            "f_unload": -1,
            "f_hood_exit": -1,
            "f_settle": -1,
            "dest_bin": "",
            "bin_slot": -1,
            "audio_ok": True,
        }
        for i in range(8)
    ]

    events: list[dict[str, Any]] = []
    f = 2  # start at frame 2 so box 0 lid-open [5,11] misses 0 mod 15

    def hold_theta(f0: int, f1: int, deg: int) -> None:
        for k in range(f0, min(f1, N_FRAMES)):
            theta_by_frame[k] = float(deg)

    def do_rotate(delta_deg: int, min_frames: int = 0) -> None:
        nonlocal f, cur_theta
        dur = max(_rot_frames(delta_deg), min_frames)
        f0 = f
        f1 = f + dur
        start_deg = float(cur_theta)
        for k in range(dur):
            u = (k + 1) / dur
            if f0 + k < N_FRAMES:
                theta_by_frame[f0 + k] = start_deg + delta_deg * _ease_in_out(u)
        cur_theta += delta_deg
        events.append({"type": "rotate", "f0": f0, "f1": f1, "delta": delta_deg, "end_theta": cur_theta})
        f = f1

    def do_load(box_id: int) -> None:
        nonlocal f
        bay_w = _bay_at_station(cur_theta, 180)
        if slots[bay_w] is not None:
            raise RuntimeError("West bay occupied on load")
        f0 = f
        f1 = f + 14
        hold_theta(f0, f1, cur_theta)
        b = boxes[box_id]
        b["f_load_start"] = f0
        b["f_open_start"] = f0 + 2
        b["f_open_end"] = f0 + 8  # 7 frames = 0.467s inclusive
        b["f_on_table"] = f1
        b["bay"] = bay_w
        slots[bay_w] = box_id
        events.append({"type": "load", "f0": f0, "f1": f1, "box_id": box_id, "bay": bay_w})
        f = f1

    exit_order: list[int] = []
    last_unload_f = -999

    def do_unload() -> int:
        nonlocal f, last_unload_f
        # Guarantee >= 17 frames (1.13s) between consecutive hood exits
        if f - last_unload_f < 17:
            pad = 17 - (f - last_unload_f)
            hold_theta(f, f + pad, cur_theta)
            f += pad
        bay_e = _bay_at_station(cur_theta, 0)
        box_id = slots[bay_e]
        if box_id is None:
            raise RuntimeError("East bay empty on unload")
        f0 = f
        f1 = f + 5
        hold_theta(f0, f1, cur_theta)
        slots[bay_e] = None
        b = boxes[box_id]
        b["f_unload"] = f0
        b["f_hood_exit"] = f0 + 12
        b["f_settle"] = f0 + 22
        exit_order.append(box_id)
        events.append({"type": "unload", "f0": f0, "f1": f1, "box_id": box_id, "bay": bay_e})
        last_unload_f = f0
        f = f1
        return box_id

    # Hold frame 0..2
    hold_theta(0, f, 0)

    # Phase 1: Fill all 4 bays with B0, B1, B2, B3
    do_load(0)
    do_rotate(90 * phase1_dirs[0])
    do_load(1)
    # Pick a rotation leaving West empty (2 occupied bays)
    rot1_cands = [d for d in (90, -90, 180, -180) if slots[_bay_at_station(cur_theta + d, 180)] is None]
    rot1 = rot1_cands[phase1_dirs[1] % len(rot1_cands)]
    do_rotate(rot1)
    do_load(2)
    # Only 1 bay is empty -> move that empty bay to West
    rot2_cands = [d for d in (90, -90, 180, -180, 270, -270) if slots[_bay_at_station(cur_theta + d, 180)] is None]
    rot2 = rot2_cands[phase1_dirs[2] % len(rot2_cands)]
    do_rotate(rot2)
    do_load(3)

    # Phase 2: 4 steady-state cycles (unload #1..#4, reload B4..B7)
    swap_info: dict[str, Any] | None = None
    for cyc in range(4):
        if cyc == swap_cycle:
            # Compound +/-450 deg rotation with mid-way 0.40s North QC swap!
            sub1 = swap_dir * swap_sub1  # +/-180 or +/-270
            sub2 = swap_dir * (450 - swap_sub1)  # +/-270 or +/-180
            # Pad 0..6 frames before sub1 so swap new_item window [f_swap+4 .. f_swap+9] avoids 0 mod 15
            sub1_dur = _rot_frames(sub1)
            f_swap_est = f + sub1_dur
            rem = (f_swap_est + 4) % 15
            if rem == 0 or rem >= 10:
                need = (2 - rem) % 15
                if need <= 8:
                    hold_theta(f, f + need, cur_theta)
                    f += need
            do_rotate(sub1)
            bay_n = _bay_at_station(cur_theta, 270)
            b_swap = slots[bay_n]
            if b_swap is None:
                return None
            f_swap0 = f
            f_swap1 = f + 10  # 2f old, 2f claw, 6f (0.40s) crisp new_item
            hold_theta(f_swap0, f_swap1, cur_theta)
            old_it = boxes[b_swap]["init_item"]
            new_it = r.choice([x for x in ITEMS if x != old_it])
            boxes[b_swap]["final_item"] = new_it
            boxes[b_swap]["swapped"] = True
            swap_info = {
                "box_id": b_swap,
                "bay": bay_n,
                "f0": f_swap0,
                "f1": f_swap1,
                "f_new_start": f_swap0 + 4,
                "f_new_end": f_swap0 + 9,
                "old_item": old_it,
                "new_item": new_it,
            }
            events.append({"type": "swap", **swap_info})
            f = f_swap1
            do_rotate(sub2)
        else:
            do_rotate(steady_rots[cyc])

        do_unload()
        # Rotate +/-180 so the empty East bay moves to West for loading next box
        align_dir = 180 if (cyc % 2 == 0) else -180
        do_rotate(align_dir)
        do_load(4 + cyc)

    # Phase 3: Drain remaining 4 boxes with varied rotations
    for d_idx in range(4):
        cands = [d for d in (90, -90, 180, -180, 270, -270) if slots[_bay_at_station(cur_theta + d, 0)] is not None]
        if not cands:
            return None
        # Prefer compact rotations near end so all settle well before N_FRAMES
        pref = [d for d in cands if abs(d) <= 180] or cands
        delta = pref[drain_dirs[d_idx] % len(pref)]
        do_rotate(delta)
        do_unload()

    # Hold final angle until end
    hold_theta(f, N_FRAMES, cur_theta)

    if swap_info is None:
        return None
    if max(b["f_settle"] for b in boxes) >= N_FRAMES - 6:
        return None
    if max(b["f_hood_exit"] for b in boxes) >= N_FRAMES - 14:
        return None

    # Check anti-1fps condition: swap new_item window + >=2 loading open windows avoid 0 mod 15
    def misses_1fps(a: int, b_end: int) -> bool:
        return all((k % 15) != 0 for k in range(a, b_end + 1))

    if not misses_1fps(swap_info["f_new_start"], swap_info["f_new_end"]):
        return None
    missed_loads = sum(1 for b in boxes if misses_1fps(b["f_open_start"], b["f_open_end"]))
    if missed_loads < 2:
        return None

    # Assign exit bins & audio fault cleanly:
    # - swap_box MUST be qualified (华东 or 华南, audio_ok=True)
    # - 1 box (not swap_box) gets audio_ok=False AND routed to 华东 or 华南
    # - n_arm_rejects (1 or 2) other boxes routed to 退回 (audio_ok=True)
    # - remaining boxes split between 华东 and 华南 (each gets >= 2 qualified)
    swap_bid = swap_info["box_id"]
    others = [bid for bid in exit_order if bid != swap_bid]
    r.shuffle(others)
    audio_fail_bid = others[0]
    arm_reject_bids = set(others[1 : 1 + n_arm_rejects])
    qual_others = others[1 + n_arm_rejects :]

    # Assign qualified boxes to 华东 / 华南
    qual_all = [swap_bid] + qual_others
    r.shuffle(qual_all)
    n_east_q = len(qual_all) // 2 + (r.choice([0, 1]) if len(qual_all) % 2 else 0)
    n_east_q = max(2, min(len(qual_all) - 2, n_east_q))
    east_q = set(qual_all[:n_east_q])

    audio_fail_bin = r.choice(["华东", "华南"])
    bin_counts = {"华东": 0, "华南": 0, "退回": 0}
    for bid in exit_order:
        b = boxes[bid]
        if bid in arm_reject_bids:
            dest = "退回"
            b["audio_ok"] = True
        elif bid == audio_fail_bid:
            dest = audio_fail_bin
            b["audio_ok"] = False
        elif bid in east_q:
            dest = "华东"
            b["audio_ok"] = True
        else:
            dest = "华南"
            b["audio_ok"] = True
        b["dest_bin"] = dest
        b["bin_slot"] = bin_counts[dest]
        bin_counts[dest] += 1

    # Verify non-degeneracy vs naive FIFO and naive fixed +90 deg
    def tally_from_order(order_items: list[str]) -> tuple[tuple[int, ...], tuple[int, ...]]:
        ec = {it: 0 for it in ITEMS}
        sc = {it: 0 for it in ITEMS}
        for pos_idx, bid in enumerate(exit_order):
            b = boxes[bid]
            if b["audio_ok"] and b["dest_bin"] in ("华东", "华南"):
                it = order_items[pos_idx]
                if b["dest_bin"] == "华东":
                    ec[it] += 1
                else:
                    sc[it] += 1
        return tuple(ec[it] for it in ITEMS), tuple(sc[it] for it in ITEMS)

    true_sig = tally_from_order([boxes[bid]["final_item"] for bid in exit_order])
    fifo_sig = tally_from_order([boxes[i]["final_item"] for i in range(8)])
    if true_sig == fifo_sig:
        return None

    # Also simulate what naive "+90 deg every rotation" would produce
    n_slots: list[int | None] = [None, None, None, None]
    n_theta = 0
    n_exits: list[int] = []
    for ev in events:
        if ev["type"] == "rotate":
            n_theta += 90
        elif ev["type"] == "load":
            bw = _bay_at_station(n_theta, 180)
            if n_slots[bw] is None:
                n_slots[bw] = ev["box_id"]
            else:
                for k in range(4):
                    if n_slots[k] is None:
                        n_slots[k] = ev["box_id"]
                        break
        elif ev["type"] == "unload":
            be = _bay_at_station(n_theta, 0)
            if n_slots[be] is not None:
                n_exits.append(n_slots[be])
                n_slots[be] = None
            else:
                for k in range(4):
                    if n_slots[k] is not None:
                        n_exits.append(n_slots[k])
                        n_slots[k] = None
                        break
    if len(n_exits) == 8:
        naive90_sig = tally_from_order([boxes[bid]["final_item"] for bid in n_exits])
        if true_sig == naive90_sig:
            return None

    return {
        "boxes": boxes,
        "exit_order": exit_order,
        "events": events,
        "swap": swap_info,
        "audio_fail_bid": audio_fail_bid,
        "arm_reject_bids": sorted(arm_reject_bids),
        "theta_by_frame": theta_by_frame,
    }


def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "X11_spec_v1")
    for _ in range(80):
        init_items = list(ITEMS) + [r.choice(ITEMS) for _ in range(4)]
        r.shuffle(init_items)
        swap_cycle = r.choice([1, 2])
        swap_dir = r.choice([1, -1])
        swap_sub1 = r.choice([180, 270])
        steady_rots = [r.choice([90, -90, 180, -180, 270, -270]) for _ in range(4)]
        phase1_dirs = [r.choice([1, -1]), r.randint(0, 5), r.randint(0, 5)]
        drain_dirs = [r.randint(0, 5) for _ in range(4)]
        n_arm_rejects = r.choice([1, 2])
        plan = _simulate_plan(
            r, init_items, swap_cycle, swap_dir, swap_sub1,
            steady_rots, phase1_dirs, drain_dirs, n_arm_rejects,
        )
        if plan is not None:
            plan["seed"] = seed
            plan["cam_phi_z"] = r.uniform(0.0, 2.0 * math.pi)
            plan["cam_phi_x"] = r.uniform(0.0, 2.0 * math.pi)
            plan["cam_phi_y"] = r.uniform(0.0, 2.0 * math.pi)
            plan["bright_phi"] = r.uniform(0.0, 2.0 * math.pi)
            return plan
    raise RuntimeError(f"Could not generate valid X11 plan for seed={seed}")


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    east = {it: 0 for it in ITEMS}
    south = {it: 0 for it in ITEMS}
    rejected = 0
    for b in s["boxes"]:
        if b["dest_bin"] == "华东" and b["audio_ok"]:
            east[b["final_item"]] += 1
        elif b["dest_bin"] == "华南" and b["audio_ok"]:
            south[b["final_item"]] += 1
        else:
            rejected += 1
    return {
        "east": east,
        "south": south,
        "rejected": rejected,
        "swap_box": s["swap"]["box_id"],
        "audio_fail_box": s["audio_fail_bid"],
    }


# ---------------------------------------------------------------- Audio synthesis

def synthesize_audio_pcm(s: dict[str, Any]) -> bytes:
    """Fast deterministic 16kHz mono s16le audio: quiet hum + 1700Hz pass chirps + 260Hz fault buzz."""
    r = rng(s["seed"], "X11_audio")
    # Build 1-second ambient conveyor hum + soft floor texture, then tile 30x
    one_sec = array.array("h", [0] * SR)
    for i in range(SR):
        t = i / SR
        hum = 190.0 * math.sin(2.0 * math.pi * 55.0 * t) + 95.0 * math.sin(2.0 * math.pi * 110.0 * t)
        noise = r.uniform(-85.0, 85.0)
        one_sec[i] = int(hum + noise)

    samples = array.array("h")
    for _ in range(DURATION):
        samples.extend(one_sec)

    # Overlay crisp tones at exact hood exit times
    for bid in s["exit_order"]:
        b = s["boxes"][bid]
        t0 = b["f_hood_exit"] / FPS
        if b["audio_ok"]:
            # Crisp high 1700 Hz double-pip (0.055s on, 0.03s off, 0.055s on)
            for off in (0.0, 0.085):
                dur = 0.055
                i0 = int(round((t0 + off) * SR))
                n = int(round(dur * SR))
                fade = max(1, int(0.006 * SR))
                for k in range(n):
                    idx = i0 + k
                    if 0 <= idx < N_SAMPLES:
                        env = min(1.0, k / fade, (n - 1 - k) / fade)
                        val = samples[idx] + int(9400.0 * env * math.sin(2.0 * math.pi * PASS_FREQ_HZ * (k / SR)))
                        samples[idx] = max(-32767, min(32767, val))
        else:
            # Heavy low 260 Hz (+ 520 Hz harmonic) sustained fault buzz (0.36s)
            dur = 0.36
            i0 = int(round(t0 * SR))
            n = int(round(dur * SR))
            fade = max(1, int(0.010 * SR))
            for k in range(n):
                idx = i0 + k
                if 0 <= idx < N_SAMPLES:
                    env = min(1.0, k / fade, (n - 1 - k) / fade)
                    tk = k / SR
                    sig = 9600.0 * math.sin(2.0 * math.pi * REJECT_FREQ_HZ * tk)
                    sig += 2600.0 * math.sin(2.0 * math.pi * (2.0 * REJECT_FREQ_HZ) * tk)
                    val = samples[idx] + int(env * sig)
                    samples[idx] = max(-32767, min(32767, val))

    return samples.tobytes()


# ---------------------------------------------------------------- Visual Renderer

def _camera_params(s: dict[str, Any], f: int) -> tuple[float, float, float, float]:
    """Return (scale, dx, dy, bright_scale) for frame f."""
    t = f / FPS
    scale = 1.0 + 0.036 * 0.5 * (1.0 - math.cos(2.0 * math.pi * t / DURATION + s["cam_phi_z"]))
    dx = 4.2 * math.sin(2.0 * math.pi * t / 17.3 + s["cam_phi_x"])
    dy = 3.2 * math.cos(2.0 * math.pi * t / 13.7 + s["cam_phi_y"])
    bright = 1.0 + 0.052 * math.sin(2.0 * math.pi * t / 9.4 + s["bright_phi"]) + 0.006 * math.sin(f * 1.7)
    return scale, dx, dy, bright


def _box_center_at(s: dict[str, Any], b: dict[str, Any], f: int) -> tuple[float, float, float, str | None, bool] | None:
    """Return (cx, cy, rot_deg, visible_icon_or_None, show_swap_claw) for box b at frame f."""
    f_ls = b["f_load_start"]
    f_on = b["f_on_table"]
    f_un = b["f_unload"]

    if f < f_ls:
        return None

    # 1. Entering & loading at 装货口
    if f < f_on:
        rel = f - f_ls
        if rel <= 1:
            u = (rel + 0.5) / 2.0
            cx = 34.0 + (LOAD_X - 34.0) * u
            return (cx, TCY, 0.0, None, False)
        if rel <= 8:
            return (LOAD_X, TCY, 0.0, b["init_item"], False)
        if rel == 9:
            return (LOAD_X, TCY, 0.0, None, False)
        u = (rel - 9) / 5.0
        cx = LOAD_X + ((TCX - R_SLOT) - LOAD_X) * u
        return (cx, TCY, 0.0, None, False)

    # 2. Riding on circular rotating turntable
    if f < f_un:
        th = s["theta_by_frame"][f]
        ang_deg = th + 90.0 * b["bay"]
        rad = math.radians(ang_deg)
        cx = TCX + R_SLOT * math.cos(rad)
        cy = TCY + R_SLOT * math.sin(rad)
        sw = s["swap"]
        if b["id"] == sw["box_id"] and sw["f0"] <= f < sw["f1"]:
            srel = f - sw["f0"]
            if srel <= 1:
                return (cx, cy, 0.0, sw["old_item"], False)
            if srel <= 3:
                return (cx, cy, 0.0, sw["new_item"], True)
            return (cx, cy, 0.0, sw["new_item"], False)
        return (cx, cy, th, None, False)

    # 3. Unloading from East -> through opaque 封箱检测罩 -> diverter -> bin slot
    rel = f - f_un
    sx, sy = BIN_SLOTS[b["dest_bin"]][b["bin_slot"]]
    if rel < 5:
        u = rel / 5.0
        cx = (TCX + R_SLOT) + (HOOD_BOX[0] - (TCX + R_SLOT)) * u
        return (cx, TCY, 0.0, None, False)
    if rel < 12:
        u = (rel - 5) / 7.0
        cx = HOOD_BOX[0] + (HOOD_EXIT_X - HOOD_BOX[0]) * u
        return (cx, TCY, 0.0, None, False)
    if rel < 15:
        u = (rel - 12) / 3.0
        cx = HOOD_EXIT_X + (634.0 - HOOD_EXIT_X) * u
        return (cx, TCY, 0.0, None, False)
    if rel < 19:
        u = (rel - 15) / 4.0
        cy = TCY + (sy - TCY) * u
        return (634.0, cy, 0.0, None, False)
    if rel < 22:
        u = (rel - 19) / 3.0
        cx = 634.0 + (sx - 634.0) * u
        return (cx, float(sy), 0.0, None, False)
    return (float(sx), float(sy), 0.0, None, False)


class _Renderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.font_14 = _pick_font(14)
        self.font_16 = _pick_font(16)
        self.base_bg = self._make_base_bg()
        self.rotor = self._make_rotor()
        self.closed_box = self._make_closed_box()
        self.open_boxes = {it: self._make_open_box(it) for it in ITEMS}
        self.crane_arm, self.crane_pos = self._make_crane_arm()
        self.hood_img = self._make_hood()
        self.claw_img = self._make_swap_claw()
        self._last_th: float | None = None
        self._last_rot_disc: Image.Image | None = None

    def _make_base_bg(self) -> Image.Image:
        r = rng(self.s["seed"], "X11_bg_tex")
        # Fast tiled 64x64 ceramic floor tile texture (subtle organic 4x4 mottled grain + grout)
        tile_w, tile_h = 64, 64
        coarse = Image.new("RGB", (16, 16), (195, 199, 204))
        cpx = coarse.load()
        for cy in range(16):
            for cx in range(16):
                n = r.randint(-5, 5)
                cpx[cx, cy] = (194 + n, 198 + n, 203 + n)
        tile = coarse.resize((tile_w, tile_h), resample=Image.Resampling.BILINEAR)
        td = ImageDraw.Draw(tile)
        td.line([(0, 0), (tile_w - 1, 0)], fill=(168, 172, 177), width=1)
        td.line([(0, 0), (0, tile_h - 1)], fill=(168, 172, 177), width=1)
        bg = Image.new("RGB", (CW, CH), (194, 198, 203))
        for ty in range(0, CH, tile_h):
            for tx in range(0, CW, tile_w):
                bg.paste(tile, (tx, ty))

        d = ImageDraw.Draw(bg)

        # Warm wooden workbench border trims at very top & bottom (natural wood texture)
        for by0, by1 in ((0, PAD_Y + 26), (PAD_Y + H - 26, CH)):
            d.rectangle([0, by0, CW, by1], fill=(128, 92, 62))
            for ly in range(by0 + 3, by1, 5):
                shade = r.randint(-12, 12)
                d.line([(0, ly), (CW, ly)], fill=(116 + shade, 82 + shade, 54 + shade), width=2)
            d.line([(0, by1), (CW, by1)], fill=(68, 46, 30), width=2)
            d.line([(0, by0), (CW, by0)], fill=(68, 46, 30), width=2)

        # Left incoming roller conveyor (装货口 -> West bay)
        cy = int(PAD_Y + TCY)
        d.rectangle([PAD_X + 24, cy - 28, PAD_X + int(TCX - R_OUTER + 6), cy + 28],
                    fill=(82, 90, 102), outline=(44, 50, 60), width=2)
        for rx in range(PAD_X + 34, PAD_X + int(TCX - R_OUTER), 14):
            d.line([(rx, cy - 24), (rx, cy + 24)], fill=(104, 114, 128), width=2)

        # Loading gate frame at LOAD_X
        lx = int(PAD_X + LOAD_X)
        d.rectangle([lx - 26, cy - 34, lx + 26, cy + 34], outline=(218, 172, 42), width=2)
        d.text((lx - 24, cy - 54), "装货口", fill=(42, 48, 58), font=self.font_16)

        # Right exit roller conveyor (East bay -> 封箱检测罩 -> diverter)
        d.rectangle([PAD_X + int(TCX + R_OUTER - 6), cy - 28, PAD_X + 654, cy + 28],
                    fill=(82, 90, 102), outline=(44, 50, 60), width=2)
        for rx in range(PAD_X + int(TCX + R_OUTER + 4), PAD_X + 650, 14):
            d.line([(rx, cy - 24), (rx, cy + 24)], fill=(104, 114, 128), width=2)

        # Vertical diverter rail (connecting East exit to the 3 bins)
        d.rectangle([PAD_X + 616, PAD_Y + 72, PAD_X + 652, PAD_Y + 394],
                    fill=(96, 104, 116), outline=(52, 58, 68), width=2)

        # Stationary outer steel bezel ring around central rotating turntable
        cx, cy_f = PAD_X + TCX, PAD_Y + TCY
        ro = R_OUTER
        d.ellipse([cx - ro - 3, cy_f - ro - 3, cx + ro + 3, cy_f + ro + 3], fill=(42, 48, 58))
        d.ellipse([cx - ro + 2, cy_f - ro + 2, cx + ro - 2, cy_f + ro - 2], fill=(56, 64, 76),
                  outline=(204, 212, 224), width=2)

        # North QC station label
        d.rectangle([int(cx - 34), int(cy_f - ro - 24), int(cx + 34), int(cy_f - ro - 4)],
                    fill=(236, 232, 214), outline=(120, 108, 72), width=1)
        d.text((int(cx - 24), int(cy_f - ro - 22)), "质检位", fill=(60, 52, 34), font=self.font_16)

        # 3 right-side shipping/reject bins
        bin_styles = {
            "华东": ((184, 224, 196), (26, 122, 62), "华东发货框"),
            "华南": ((184, 206, 236), (28, 78, 186), "华南发货框"),
            "退回": ((236, 196, 186), (176, 52, 38), "质检退回框"),
        }
        for key, (x0, y0, x1, y1) in BINS.items():
            fc, ec, label = bin_styles[key]
            d.rectangle([PAD_X + x0, PAD_Y + y0, PAD_X + x1, PAD_Y + y1], fill=fc, outline=ec, width=3)
            d.text((PAD_X + x0 + 8, PAD_Y + y0 + 5), label, fill=ec, font=self.font_16)

        return bg

    def _make_rotor(self) -> Image.Image:
        """248x248 RGBA circular rotating turntable disc with 4 bold identical spokes & rim ticks."""
        sz = int(R_DISC * 2) + 4  # 248
        c = sz / 2.0
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        # Rotating circular steel platter
        d.ellipse([c - R_DISC, c - R_DISC, c + R_DISC, c + R_DISC],
                  fill=(108, 118, 132, 255), outline=(72, 80, 92, 255), width=2)
        # Subtle inner concentric groove
        d.ellipse([c - 102, c - 102, c + 102, c + 102], outline=(86, 96, 110, 255), width=2)

        # 4 identical bay pockets at 0, 90, 180, 270 deg (visually identical!)
        for k in range(4):
            rad = math.radians(k * 90.0)
            bx = c + R_SLOT * math.cos(rad)
            by = c + R_SLOT * math.sin(rad)
            d.rectangle([bx - 22, by - 22, bx + 22, by + 22],
                        fill=(92, 102, 116, 255), outline=(146, 156, 170, 255), width=2)

        # 4 bold identical radial spokes at 45, 135, 225, 315 deg + bright high-contrast outer caps
        for k in range(4):
            deg = 45.0 + k * 90.0
            rad = math.radians(deg)
            ux, uy = math.cos(rad), math.sin(rad)
            px, py = -uy, ux
            # Main steel spoke bar
            pts = [
                (c + 18 * ux - 5 * px, c + 18 * uy - 5 * py),
                (c + (R_DISC - 4) * ux - 5 * px, c + (R_DISC - 4) * uy - 5 * py),
                (c + (R_DISC - 4) * ux + 5 * px, c + (R_DISC - 4) * uy + 5 * py),
                (c + 18 * ux + 5 * px, c + 18 * uy + 5 * py),
            ]
            d.polygon(pts, fill=(178, 188, 200, 255), outline=(58, 66, 78, 255))
            # Wide high-contrast white/dark spoke end-cap in clear outer annulus r in [104, 120]
            cap = [
                (c + 103 * ux - 11 * px, c + 103 * uy - 11 * py),
                (c + 120 * ux - 11 * px, c + 120 * uy - 11 * py),
                (c + 120 * ux + 11 * px, c + 120 * uy + 11 * py),
                (c + 103 * ux + 11 * px, c + 103 * uy + 11 * py),
            ]
            d.polygon(cap, fill=(242, 246, 252, 255), outline=(42, 48, 58, 255))

        # Subtle minor rim ticks at 0, 90, 180, 270 deg + intermediate 15 deg dark notches
        for deg in range(0, 360, 15):
            if (deg - 45) % 90 == 0:
                continue
            rad = math.radians(deg)
            ux, uy = math.cos(rad), math.sin(rad)
            r0 = 109 if deg % 45 == 0 else 114
            w = 3 if deg % 45 == 0 else 2
            col = (44, 52, 64, 255) if deg % 45 == 0 else (76, 86, 98, 255)
            d.line([(c + r0 * ux, c + r0 * uy), (c + 120 * ux, c + 120 * uy)], fill=col, width=w)

        # Central hub cap
        d.ellipse([c - 20, c - 20, c + 20, c + 20], fill=(66, 74, 86, 255), outline=(196, 204, 214, 255), width=2)
        d.ellipse([c - 8, c - 8, c + 8, c + 8], fill=(156, 166, 178, 255))
        return img

    def _make_closed_box(self) -> Image.Image:
        """100% identical sealed kraft carton (zero text, zero unique marks)."""
        sz = BOX_SIZE
        im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([1, 1, sz - 2, sz - 2], fill=(198, 148, 92, 255), outline=(108, 72, 36, 255), width=2)
        # Central sealing tape strip
        d.rectangle([3, sz // 2 - 4, sz - 4, sz // 2 + 4], fill=(166, 120, 68, 255))
        d.line([(3, sz // 2), (sz - 4, sz // 2)], fill=(128, 88, 46, 255), width=1)
        return im

    def _make_open_box(self, item: str) -> Image.Image:
        """Open-lid kraft carton with folded-out flaps and pure graphic icon inside (ZERO text)."""
        sz = BOX_SIZE + 14  # 52x52 to show open cardboard flaps cleanly
        pad = 7
        im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # 4 folded-out kraft flaps
        d.rectangle([pad + 2, 1, sz - pad - 2, pad + 1], fill=(214, 168, 112, 255), outline=(112, 76, 38, 255), width=1)
        d.rectangle([pad + 2, sz - pad - 1, sz - pad - 2, sz - 1], fill=(214, 168, 112, 255), outline=(112, 76, 38, 255), width=1)
        d.rectangle([1, pad + 2, pad + 1, sz - pad - 2], fill=(192, 144, 88, 255), outline=(112, 76, 38, 255), width=1)
        d.rectangle([sz - pad - 1, pad + 2, sz - 1, sz - pad - 2], fill=(192, 144, 88, 255), outline=(112, 76, 38, 255), width=1)

        # Dark recessed interior cavity
        d.rectangle([pad, pad, sz - pad, sz - pad], fill=(54, 42, 32, 255), outline=(118, 80, 42, 255), width=2)
        cx, cy = sz // 2, sz // 2

        if item == "红苹果":
            # Vivid crimson round apple + specular highlight + brown stem + green leaf
            d.ellipse([cx - 12, cy - 10, cx + 12, cy + 13], fill=(236, 26, 34, 255), outline=(140, 12, 18, 255), width=1)
            d.ellipse([cx - 7, cy - 6, cx - 2, cy - 1], fill=(255, 168, 168, 255))
            d.line([(cx, cy - 10), (cx + 1, cy - 14)], fill=(120, 74, 32, 255), width=2)
            d.polygon([(cx + 1, cy - 13), (cx + 9, cy - 15), (cx + 6, cy - 9)], fill=(48, 196, 68, 255))
        elif item == "蓝水瓶":
            # Tall vivid cobalt vertical bottle + cap + white label band
            d.rectangle([cx - 4, cy - 15, cx + 4, cy - 10], fill=(168, 222, 255, 255), outline=(18, 66, 160, 255), width=1)
            d.rounded_rectangle([cx - 7, cy - 10, cx + 7, cy + 14], radius=3,
                                fill=(22, 102, 246, 255), outline=(14, 52, 148, 255), width=1)
            d.rectangle([cx - 6, cy - 2, cx + 6, cy + 4], fill=(224, 242, 255, 255))
        elif item == "黄积木":
            # Bold vivid golden-yellow 5-pointed star / triangle block
            pts = []
            for k in range(10):
                ang = math.radians(-90 + k * 36)
                rr = 14 if k % 2 == 0 else 6
                pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
            d.polygon(pts, fill=(252, 224, 18, 255), outline=(176, 122, 8, 255))
        elif item == "绿药盒":
            # Vivid emerald-green rectangular medicine box with crisp white cross
            d.rounded_rectangle([cx - 12, cy - 11, cx + 12, cy + 11], radius=2,
                                fill=(22, 198, 76, 255), outline=(12, 104, 42, 255), width=1)
            d.rectangle([cx - 3, cy - 7, cx + 3, cy + 7], fill=(252, 255, 252, 255))
            d.rectangle([cx - 7, cy - 3, cx + 7, cy + 3], fill=(252, 255, 252, 255))
        return im

    def _make_crane_arm(self) -> tuple[Image.Image, tuple[int, int]]:
        """Semi-occluding diagonal overhead crane arm spanning the South-East quadrant of the turntable."""
        x0, y0, x1, y1 = 290, 276, 464, 444
        w, h = x1 - x0, y1 - y0
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # Anchor pedestal at bottom-left of patch
        d.rounded_rectangle([6, h - 42, 54, h - 6], radius=6,
                            fill=(52, 58, 68, 255), outline=(28, 32, 40, 255), width=2)
        # Diagonal girder beam crossing SE arc (32 deg .. 105 deg from turntable center)
        beam = [(18, h - 34), (132, 12), (154, 28), (40, h - 18)]
        # Soft drop shadow
        sh = [(x + 4, y + 5) for x, y in beam]
        d.polygon(sh, fill=(20, 24, 30, 96))
        d.polygon(beam, fill=(64, 72, 84, 255), outline=(28, 32, 38, 255))
        # Yellow hazard stripes along girder
        for t_idx in range(6):
            u0 = 0.10 + t_idx * 0.14
            u1 = u0 + 0.07
            p0 = (18 + (132 - 18) * u0, (h - 34) + (12 - (h - 34)) * u0)
            p1 = (18 + (132 - 18) * u1, (h - 34) + (12 - (h - 34)) * u1)
            p2 = (40 + (154 - 40) * u1, (h - 18) + (28 - (h - 18)) * u1)
            p3 = (40 + (154 - 40) * u0, (h - 18) + (28 - (h - 18)) * u0)
            d.polygon([p0, p1, p2, p3], fill=(228, 178, 32, 255))
        # Pivot bolt
        d.ellipse([20, h - 34, 40, h - 14], fill=(164, 172, 184, 255), outline=(36, 42, 50, 255), width=2)
        return im, (PAD_X + x0, PAD_Y + y0)

    def _make_hood(self) -> Image.Image:
        """Opaque steel sealing/inspection hood (封箱检测罩)."""
        x0, y0, x1, y1 = HOOD_BOX
        w, h = x1 - x0, y1 - y0
        im = Image.new("RGB", (w, h), (52, 60, 72))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, w - 1, h - 1], fill=(52, 60, 72), outline=(26, 32, 40), width=3)
        d.rectangle([6, 6, w - 7, h - 7], outline=(94, 106, 122), width=1)
        # Yellow/black top & bottom safety trim
        for x in range(8, w - 12, 16):
            d.rectangle([x, 8, x + 8, 14], fill=(216, 172, 38))
            d.rectangle([x, h - 14, x + 8, h - 8], fill=(216, 172, 38))
        d.text((14, h // 2 - 10), "封箱检测罩", fill=(232, 238, 246), font=self.font_16)
        return im

    def _make_swap_claw(self) -> Image.Image:
        im = Image.new("RGBA", (40, 48), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([15, 0, 25, 28], fill=(78, 86, 98, 255), outline=(32, 38, 46, 255), width=2)
        d.polygon([(6, 28), (34, 28), (28, 44), (12, 44)], fill=(224, 148, 32, 255), outline=(64, 42, 16, 255))
        return im

    def render_frame(self, f: int) -> Image.Image:
        img = self.base_bg.copy()

        # 1. Paste rotated turntable disc (PIL rotate is CCW, our +theta is CW -> rotate(-theta))
        th = self.s["theta_by_frame"][f]
        if self._last_rot_disc is None or self._last_th != th:
            self._last_rot_disc = self.rotor.rotate(-th, resample=Image.Resampling.BILINEAR)
            self._last_th = th
        rot_disc = self._last_rot_disc
        rx = int(round(PAD_X + TCX - rot_disc.width / 2.0))
        ry = int(round(PAD_Y + TCY - rot_disc.height / 2.0))
        img.paste(rot_disc, (rx, ry), rot_disc)

        # 2. Paste all active boxes
        claw_pos: tuple[int, int] | None = None
        led_on = False
        diverter_y: float | None = None
        for b in self.s["boxes"]:
            st = _box_center_at(self.s, b, f)
            if st is None:
                continue
            cx, cy, rot_deg, vis_item, show_claw = st
            if b["f_hood_exit"] <= f <= b["f_hood_exit"] + 2:
                led_on = True
            if b["f_hood_exit"] <= f < b["f_settle"]:
                diverter_y = cy
            if vis_item is not None:
                sp = self.open_boxes[vis_item]
            else:
                sp = self.closed_box
                if abs(rot_deg % 90.0) > 0.5:
                    sp = sp.rotate(-rot_deg, resample=Image.Resampling.BILINEAR, expand=True)
            px = int(round(PAD_X + cx - sp.width / 2.0))
            py = int(round(PAD_Y + cy - sp.height / 2.0))
            img.paste(sp, (px, py), sp)
            if show_claw:
                claw_pos = (int(round(PAD_X + cx - 20)), int(round(PAD_Y + cy - 36)))

        # 3. Draw animated mechanical diverter pusher bar (if active)
        d = ImageDraw.Draw(img)
        if diverter_y is not None:
            dy = int(round(PAD_Y + diverter_y))
            d.rectangle([PAD_X + 610, dy - 7, PAD_X + 658, dy + 7],
                        fill=(218, 126, 36), outline=(72, 42, 16), width=2)

        # 4. Paste semi-occluding crane arm OVER turntable & boxes
        img.paste(self.crane_arm, self.crane_pos, self.crane_arm)

        # 5. Paste opaque 封箱检测罩 OVER exiting boxes
        img.paste(self.hood_img, (PAD_X + HOOD_BOX[0], PAD_Y + HOOD_BOX[1]))

        # 6. Identical neutral amber exit LED on hood (same for pass & fail -> zero visual spoiler!)
        lx = PAD_X + HOOD_BOX[2] - 12
        ly = PAD_Y + HOOD_BOX[1] + 22
        led_col = (255, 206, 48) if led_on else (106, 86, 38)
        d.ellipse([lx - 5, ly - 5, lx + 5, ly + 5], fill=led_col, outline=(28, 32, 38), width=1)

        # 7. Paste QC swap claw if active
        if claw_pos is not None:
            img.paste(self.claw_img, claw_pos, self.claw_img)

        # 8. Smooth subtle camera zoom (1.00x -> 1.036x) + slow pan drift + lighting drift
        scale, dx, dy, bright = _camera_params(self.s, f)
        cw_cur = W / scale
        ch_cur = H / scale
        cx_cur = CW / 2.0 + dx
        cy_cur = CH / 2.0 + dy
        crop_box = (
            cx_cur - cw_cur / 2.0,
            cy_cur - ch_cur / 2.0,
            cx_cur + cw_cur / 2.0,
            cy_cur + ch_cur / 2.0,
        )
        out = img.resize((W, H), resample=Image.Resampling.NEAREST, box=crop_box)
        lut = [min(255, max(0, int(round(i * bright)))) for i in range(256)] * 3
        return out.point(lut)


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
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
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
        q: queue.Queue[bytes | None] = queue.Queue(maxsize=4)
        writer_err: list[BaseException] = []

        def _feeder() -> None:
            try:
                while True:
                    chunk = q.get()
                    if chunk is None:
                        break
                    proc.stdin.write(chunk)
                proc.stdin.close()
            except BaseException as exc:
                writer_err.append(exc)

        th = threading.Thread(target=_feeder, daemon=True)
        th.start()
        try:
            for f in range(N_FRAMES):
                q.put(renderer.render_frame(f).tobytes())
            q.put(None)
            th.join()
            if writer_err:
                raise writer_err[0]
            stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(f"ffmpeg failed (rc={rc}): {stderr}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
