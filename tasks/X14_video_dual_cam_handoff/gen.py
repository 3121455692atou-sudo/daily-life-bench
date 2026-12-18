"""Generator and constructive ground truth for X14 (video_dual_cam_handoff).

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

W, H = 640, 360
FPS = 15
DURATION = 24
N_FRAMES = FPS * DURATION  # 360 frames
PORCH_TIME = 1.0  # seconds walking through blind porch between Hall exit & Corridor entry

HALL_VIDEO = "大厅监控.mp4"
CORR_VIDEO = "走廊监控.mp4"
NOTE_NAME = "安保说明.txt"

LOCKER_IDS = ("L1", "L2", "L3", "L4", "L5", "L6")
LOCKER_X = 46
LOCKER_YS = (64, 112, 160, 208, 256, 304)

HALL_EXIT_X = 610.0
HALL_EXIT_Y = 180.0
CORR_ENTRY_X = 26.0
CORR_ENTRY_Y = 185.0

TABLE_BOX = (274, 148, 366, 212)
LED_CENTER = (612, 26)
LED_BOX = (552, 10, 630, 42)
PULSE_DUR = 0.40  # 6 frames at 15 fps

ROOM_NAMES = ("财务室", "会议室", "研发室")
ROOM_SLOT_YS = (91, 185, 279)  # vertical centers of top/mid/bot rooms
ROOM_BOXES = (
    (468, 48, 628, 134),
    (468, 142, 628, 228),
    (468, 236, 628, 322),
)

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
        "cn_14": _pick_font(CN_FONT_CANDIDATES, 14),
        "cn_16": _pick_font(CN_FONT_CANDIDATES, 16),
        "mono_13": _pick_font(MONO_FONT_CANDIDATES, 13),
        "mono_15": _pick_font(MONO_FONT_CANDIDATES, 15),
    }


def _eval_wps(wps: list[tuple[float, float, float]], t: float) -> tuple[float, float] | None:
    if not wps or t < wps[0][0] or t > wps[-1][0]:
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


def _eval_facing(wps: list[tuple[float, float, float]], t: float) -> int:
    """Return +1 facing right, -1 facing left."""
    if not wps or t < wps[0][0] or t > wps[-1][0]:
        return 1
    for i in range(len(wps) - 1):
        t0, x0, _ = wps[i]
        t1, x1, _ = wps[i + 1]
        if t0 <= t <= t1:
            if abs(x1 - x0) > 2.0:
                return 1 if x1 >= x0 else -1
    return 1


def _build_hall_normal(
    locker_idx: int,
    t_out: float,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], tuple[float, float]]:
    """Return (person_wps, bag_wps, (t_open0, t_open1)) for a non-swapping Hall employee."""
    ly = float(LOCKER_YS[locker_idx])
    # Bypass table cleanly via top lane (y=68) for L1..L3 or bottom lane (y=292) for L4..L6
    lane_y = 68.0 if locker_idx <= 2 else 292.0

    # Walk backward from exact t_out at x=610
    # Exit segment: (480, lane_y) -> (610, 180) -> (660, 180)
    t_past = t_out + 0.35
    t_turn = t_out - 0.95
    t_mid = t_turn - 1.50
    t_leave_locker = t_mid - 0.65
    t_arr_locker = t_leave_locker - 0.45
    t_appear = t_arr_locker - 0.65

    start_y = 26.0 if locker_idx <= 2 else 334.0
    p_wps = [
        (t_appear, 118.0, start_y),
        (t_arr_locker, 102.0, ly),
        (t_leave_locker, 102.0, ly),
        (t_mid, 210.0, lane_y),
        (t_turn, 480.0, lane_y),
        (t_out, HALL_EXIT_X, HALL_EXIT_Y),
        (t_past, 658.0, HALL_EXIT_Y),
    ]
    # Briefcase appears at locker at t_arr_locker + 0.15, held slightly ahead/below person (+14, +10)
    b_wps = [
        (t_arr_locker + 0.15, 86.0, ly),
        (t_leave_locker, 116.0, ly + 10.0),
        (t_mid, 224.0, lane_y + 10.0),
        (t_turn, 494.0, lane_y + 10.0),
        (t_out, HALL_EXIT_X + 14.0, HALL_EXIT_Y + 10.0),
        (t_past, 672.0, HALL_EXIT_Y + 10.0),
    ]
    return p_wps, b_wps, (t_arr_locker, t_leave_locker)


def _build_hall_swap_pair(
    lk_top: int,
    lk_bot: int,
    t_out_top: float,
    t_out_bot: float,
) -> tuple[
    list[tuple[float, float, float]],
    list[tuple[float, float, float]],
    list[tuple[float, float, float]],
    list[tuple[float, float, float]],
    tuple[float, float],
    tuple[float, float],
]:
    """Build two employees meeting at the central tea table and smoothly swapping briefcases!

    Employee top (takes bag_A from lk_top) -> leaves Hall at t_out_top carrying bag_B (from lk_bot)!
    Employee bot (takes bag_B from lk_bot) -> leaves Hall at t_out_bot carrying bag_A (from lk_top)!
    """
    ly_t = float(LOCKER_YS[lk_top])
    ly_b = float(LOCKER_YS[lk_bot])

    t_meet = t_out_top - 3.60  # arrive at tea table around T ~ 6.5
    t_place = t_meet + 0.25
    t_s1 = t_place + 0.22
    t_s2 = t_place + 0.45
    t_s3 = t_place + 0.68
    t_slide_end = t_place + 0.90
    t_pick = t_slide_end + 0.25  # total table dwell = 1.40s

    # Approach to tea table
    t_leave_lk_t = t_meet - 1.45
    t_arr_lk_t = t_leave_lk_t - 0.45
    t_app_t = t_arr_lk_t - 0.65

    t_leave_lk_b = t_meet - 1.45
    t_arr_lk_b = t_leave_lk_b - 0.45
    t_app_b = t_arr_lk_b - 0.65

    # Departures from tea table
    t_dep_t = t_pick + 0.05
    t_mid_t = t_out_top - 0.90
    t_past_t = t_out_top + 0.35

    t_dep_b = t_pick + 0.85  # bot employee pauses briefly so they exit 1.6s apart
    t_mid_b = t_out_bot - 0.90
    t_past_b = t_out_bot + 0.35

    p_top = [
        (t_app_t, 128.0, 26.0),
        (t_arr_lk_t, 102.0, ly_t),
        (t_leave_lk_t, 102.0, ly_t),
        (t_meet, 318.0, 126.0),
        (t_dep_t, 318.0, 126.0),
        (t_mid_t, 470.0, 126.0),
        (t_out_top, HALL_EXIT_X, HALL_EXIT_Y),
        (t_past_t, 658.0, HALL_EXIT_Y),
    ]
    p_bot = [
        (t_app_b, 128.0, 334.0),
        (t_arr_lk_b, 102.0, ly_b),
        (t_leave_lk_b, 102.0, ly_b),
        (t_meet, 318.0, 234.0),
        (t_dep_b, 318.0, 234.0),
        (t_mid_b, 470.0, 234.0),
        (t_out_bot, HALL_EXIT_X, HALL_EXIT_Y),
        (t_past_b, 658.0, HALL_EXIT_Y),
    ]

    # Bag A starts at lk_top (carried by p_top), slides around LEFT semicircle on table to p_bot, exits at t_out_bot!
    bag_a = [
        (t_arr_lk_t + 0.15, 86.0, ly_t),
        (t_leave_lk_t, 116.0, ly_t + 10.0),
        (t_meet, 318.0, 140.0),
        (t_place, 318.0, 158.0),
        (t_s1, 297.0, 165.0),
        (t_s2, 290.0, 180.0),  # circular arc on left -> always >= 44px from bag_b!
        (t_s3, 297.0, 195.0),
        (t_slide_end, 318.0, 202.0),
        (t_pick, 318.0, 220.0),
        (t_dep_b, 318.0, 220.0),
        (t_mid_b, 484.0, 244.0),
        (t_out_bot, HALL_EXIT_X + 14.0, HALL_EXIT_Y + 10.0),
        (t_past_b, 672.0, HALL_EXIT_Y + 10.0),
    ]

    # Bag B starts at lk_bot (carried by p_bot), slides around RIGHT semicircle on table to p_top, exits at t_out_top!
    bag_b = [
        (t_arr_lk_b + 0.15, 86.0, ly_b),
        (t_leave_lk_b, 116.0, ly_b + 10.0),
        (t_meet, 318.0, 220.0),
        (t_place, 318.0, 202.0),
        (t_s1, 339.0, 195.0),
        (t_s2, 346.0, 180.0),  # circular arc on right -> always >= 44px from bag_a!
        (t_s3, 339.0, 165.0),
        (t_slide_end, 318.0, 158.0),
        (t_pick, 318.0, 140.0),
        (t_dep_t, 318.0, 140.0),
        (t_mid_t, 484.0, 136.0),
        (t_out_top, HALL_EXIT_X + 14.0, HALL_EXIT_Y + 10.0),
        (t_past_t, 672.0, HALL_EXIT_Y + 10.0),
    ]

    return p_top, p_bot, bag_a, bag_b, (t_arr_lk_t, t_leave_lk_t), (t_arr_lk_b, t_leave_lk_b)


def _room_drop_pos(room_slot_idx: int, drop_idx: int) -> tuple[float, float]:
    """Back-row slots filled FIRST so later arrivals to front-row never walk through parked bags."""
    cy = float(ROOM_SLOT_YS[room_slot_idx])
    coords = [
        (578.0, cy - 18.0),  # 0: back-top
        (578.0, cy + 18.0),  # 1: back-bot
        (514.0, cy - 18.0),  # 2: front-top
        (514.0, cy + 18.0),  # 3: front-bot
    ]
    return coords[drop_idx % 4]


def _build_corr_track(
    t_in: float,
    dest_room_slot: int,
    drop_idx: int,
    red_herring_room_slot: int | None = None,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Build corridor person & briefcase waypoints from left entrance (x=26 at t_in) into destination room."""
    sx, sy = _room_drop_pos(dest_room_slot, drop_idx)
    ry = float(ROOM_SLOT_YS[dest_room_slot])

    t_pre = t_in - 0.25
    t_branch = t_in + 1.45  # x=26 -> x=350
    t_align = t_branch + 0.40  # turn vertically at x=350 (clear of room sign plates at x=402..462!)
    t_door = t_align + 0.40  # enter doorway at (468, ry)
    t_drop = t_door + 0.45  # walk inside room to drop slot (sx, sy)
    t_step = t_drop + 0.25  # step aside neatly inside room

    end_world_t = float(DURATION) + 6.0

    # Briefcase stays at (sx, sy) inside destination room forever!
    b_wps = [
        (t_pre, -2.0, CORR_ENTRY_Y + 10.0),
        (t_in, CORR_ENTRY_X + 14.0, CORR_ENTRY_Y + 10.0),
        (t_branch, 364.0, CORR_ENTRY_Y + 10.0),
        (t_align, 364.0, ry + 8.0),
        (t_door, 474.0, sy),
        (t_drop, sx, sy),
        (end_world_t, sx, sy),
    ]

    if red_herring_room_slot is None:
        p_wps = [
            (t_pre, -16.0, CORR_ENTRY_Y),
            (t_in, CORR_ENTRY_X, CORR_ENTRY_Y),
            (t_branch, 350.0, CORR_ENTRY_Y),
            (t_align, 350.0, ry),
            (t_door, 462.0, sy),
            (t_drop, sx + 10.0, sy),
            (t_step, sx + 24.0, sy),
            (end_world_t, sx + 24.0, sy),
        ]
    else:
        # Red herring! Leaves briefcase on table in dest_room_slot, walks back EMPTY-HANDED to another room!
        ry2 = float(ROOM_SLOT_YS[red_herring_room_slot])
        t_pause = t_drop + 0.35
        t_back_door = t_pause + 0.45
        t_hall_x = t_back_door + 0.40
        t_vert = t_hall_x + 0.65
        t_in_r2 = t_vert + 0.75
        p_wps = [
            (t_pre, -16.0, CORR_ENTRY_Y),
            (t_in, CORR_ENTRY_X, CORR_ENTRY_Y),
            (t_branch, 350.0, CORR_ENTRY_Y),
            (t_align, 350.0, ry),
            (t_door, 462.0, sy),
            (t_drop, sx + 10.0, sy),
            (t_pause, sx + 10.0, sy),
            (t_back_door, 456.0, ry),
            (t_hall_x, 372.0, ry),
            (t_vert, 372.0, ry2),
            (t_in_r2, 608.0, ry2),
            (end_world_t, 608.0, ry2),
        ]

    return p_wps, b_wps


def _group_by_room(pairs: list[tuple[str, str]]) -> dict[str, list[str]]:
    out = {rm: [] for rm in ROOM_NAMES}
    for lk, rm in pairs:
        out[rm].append(lk)
    for rm in ROOM_NAMES:
        out[rm].sort()
    return out


def spec(seed: int) -> dict[str, Any]:
    r = rng(seed, "X14_spec_v1")

    # 1) Camera offset dt: Corridor starts dt seconds AFTER Hall (+ late, - early)
    mag = r.choice([1.8, 2.0, 2.2, 2.4, 2.6, 2.8, 3.0, 3.2, 3.4, 3.6, 3.8, 4.0, 4.2])
    sign = r.choice([-1, 1])
    dt = round(sign * mag, 1)

    # 2) Shared non-periodic fire-inspection LED pulse times strictly inside [4.8, 18.2]
    p1 = round(r.uniform(4.8, 5.8), 1)
    gap1 = round(r.uniform(3.6, 4.4), 1)
    gap2 = round(r.uniform(6.4, 7.5), 1)
    pulses = [p1, round(p1 + gap1, 1), round(p1 + gap1 + gap2, 1)]

    # 3) Randomize vertical ordering of the 3 rooms on the right side of the corridor
    room_order = list(ROOM_NAMES)
    r.shuffle(room_order)
    room_to_slot = {rm: idx for idx, rm in enumerate(room_order)}

    # 4) Randomize locker order & room assignments ensuring every trap strictly changes the answer!
    for _attempt in range(120):
        lk_order = list(range(6))
        r.shuffle(lk_order)
        # Ensure swap pair lockers (indices 2 and 3) don't cross paths before reaching top/bottom of tea table
        if lk_order[2] > lk_order[3]:
            lk_order[2], lk_order[3] = lk_order[3], lk_order[2]

        # Base Hall exit times (spaced >= 1.6s, with a 3.2s middle gap for Decoy 2)
        t_outs = [
            round(5.3 + r.uniform(-0.1, 0.1), 2),
            round(6.9 + r.uniform(-0.1, 0.1), 2),
            round(10.1 + r.uniform(-0.1, 0.1), 2),
            round(11.7 + r.uniform(-0.1, 0.1), 2),
            round(13.7 + r.uniform(-0.1, 0.1), 2),
            round(15.3 + r.uniform(-0.1, 0.1), 2),
        ]
        # Corridor entries for the 6 Hall people
        t_ins_hall = [round(t + PORCH_TIME, 2) for t in t_outs]
        # 2 elevator-lobby decoy entries in Corridor (breaks FIFO and dt=0!)
        t_dec0 = round(4.65 + r.uniform(-0.05, 0.10), 2)
        t_dec1 = round(9.50 + r.uniform(-0.08, 0.08), 2)

        # Assign destination rooms to the 6 Hall exiting people (p_exit[0..5]) and 2 decoys
        # Every room gets at least 1 of the 6 Hall briefcases (distribution e.g. 2,2,2 or 3,2,1)
        room_pool = [0, 0, 1, 1, 2, 2]
        if r.random() < 0.45:
            extra = r.choice([0, 1, 2])
            drop_r = r.choice([x for x in (0, 1, 2) if x != extra])
            room_pool.remove(drop_r)
            room_pool.append(extra)
        r.shuffle(room_pool)

        # Trap constraint 1: Swap pair (p_exit 2 and 3) MUST go to DIFFERENT rooms!
        if room_pool[2] == room_pool[3]:
            continue

        # Assign rooms for decoys (choose different from neighbors to maximize error on naive matching)
        dec0_room = r.choice([x for x in (0, 1, 2) if x != room_pool[0]])
        dec1_room = r.choice([x for x in (0, 1, 2) if x != room_pool[2]])

        # Pick Red-Herring person among early/mid Hall people (index 0 or 1 so hallway walk is super clear)
        rh_idx = r.choice([0, 1])
        rh_bag_room = room_pool[rh_idx]
        rh_person_room = r.choice([x for x in (0, 1, 2) if x != rh_bag_room])

        # Trace true locker -> final room mapping!
        # Remember: at tea table, p_exit[2] (top) carries bag from lk_order[3],
        # and p_exit[3] (bot) carries bag from lk_order[2]!
        bag_origin_of_exit = [
            LOCKER_IDS[lk_order[0]],
            LOCKER_IDS[lk_order[1]],
            LOCKER_IDS[lk_order[3]],  # SWAPPED!
            LOCKER_IDS[lk_order[2]],  # SWAPPED!
            LOCKER_IDS[lk_order[4]],
            LOCKER_IDS[lk_order[5]],
        ]
        bag_origin_noswap = [LOCKER_IDS[lk_order[i]] for i in range(6)]

        true_map = _group_by_room(
            [(bag_origin_of_exit[i], room_order[room_pool[i]]) for i in range(6)]
        )
        noswap_map = _group_by_room(
            [(bag_origin_noswap[i], room_order[room_pool[i]]) for i in range(6)]
        )
        # Red herring person-tracking wrong map
        rh_rooms = list(room_pool)
        rh_rooms[rh_idx] = rh_person_room
        person_map = _group_by_room(
            [(bag_origin_of_exit[i], room_order[rh_rooms[i]]) for i in range(6)]
        )

        # Build all 8 corridor events (sorted by world time T_in)
        all_corr = [
            {"kind": "decoy", "id": "D0", "t_in": t_dec0, "room_slot": dec0_room, "rh_room": None},
            {"kind": "decoy", "id": "D1", "t_in": t_dec1, "room_slot": dec1_room, "rh_room": None},
        ]
        for i in range(6):
            all_corr.append({
                "kind": "hall",
                "hall_exit_idx": i,
                "id": f"H{i}",
                "origin_locker": bag_origin_of_exit[i],
                "t_in": t_ins_hall[i],
                "room_slot": room_pool[i],
                "rh_room": rh_person_room if i == rh_idx else None,
            })
        all_corr.sort(key=lambda e: e["t_in"])

        # Check naive FIFO (matching first 6 corridor entries to the 6 Hall exits)
        fifo_map = _group_by_room(
            [(bag_origin_of_exit[i], room_order[all_corr[i]["room_slot"]]) for i in range(6)]
        )

        # Check naive dt=0 matching (match each t_out + 1.0 to nearest corridor t_corr = t_in - dt)
        def _nearest_match(assumed_dt: float) -> dict[str, list[str]]:
            pairs = []
            for i in range(6):
                exp_t_corr = t_outs[i] + PORCH_TIME - assumed_dt
                best = min(all_corr, key=lambda ev: abs((ev["t_in"] - dt) - exp_t_corr))
                pairs.append((bag_origin_of_exit[i], room_order[best["room_slot"]]))
            return _group_by_room(pairs)

        zero_dt_map = _nearest_match(0.0)
        flip_dt_map = _nearest_match(-dt)

        if (
            noswap_map != true_map
            and person_map != true_map
            and fifo_map != true_map
            and zero_dt_map != true_map
            and flip_dt_map != true_map
        ):
            # Also check room drop-slot capacity (max 4 bags per room including decoys)
            counts = [0, 0, 0]
            for ev in all_corr:
                counts[ev["room_slot"]] += 1
            if max(counts) <= 4:
                break
    else:
        raise RuntimeError(f"seed={seed}: failed to find valid X14 assignment")

    # Build Hall trajectories
    hall_people: list[list[tuple[float, float, float]]] = []
    hall_bags: list[dict[str, Any]] = []
    locker_opens: list[tuple[int, float, float]] = []

    for i in (0, 1, 4, 5):
        pw, bw, op = _build_hall_normal(lk_order[i], t_outs[i])
        hall_people.append(pw)
        hall_bags.append({"origin": LOCKER_IDS[lk_order[i]], "t_out": t_outs[i], "wps": bw})
        locker_opens.append((lk_order[i], op[0], op[1]))

    pt, pb, ba, bb, op_t, op_b = _build_hall_swap_pair(lk_order[2], lk_order[3], t_outs[2], t_outs[3])
    hall_people.extend([pt, pb])
    hall_bags.append({"origin": LOCKER_IDS[lk_order[2]], "t_out": t_outs[3], "wps": ba})
    hall_bags.append({"origin": LOCKER_IDS[lk_order[3]], "t_out": t_outs[2], "wps": bb})
    locker_opens.append((lk_order[2], op_t[0], op_t[1]))
    locker_opens.append((lk_order[3], op_b[0], op_b[1]))

    # Build Corridor trajectories (assign non-overlapping drop slots per room)
    corr_people: list[list[tuple[float, float, float]]] = []
    corr_bags: list[dict[str, Any]] = []
    room_drop_cnt = [0, 0, 0]
    for ev in all_corr:
        rs = ev["room_slot"]
        d_idx = room_drop_cnt[rs]
        room_drop_cnt[rs] += 1
        pw, bw = _build_corr_track(ev["t_in"], rs, d_idx, ev["rh_room"])
        corr_people.append(pw)
        corr_bags.append({
            "id": ev["id"],
            "t_in": ev["t_in"],
            "room": room_order[rs],
            "wps": bw,
        })

    # Verify zero collisions between moving briefcases in Hall & Corridor!
    for f in range(N_FRAMES):
        th = f / FPS
        hb_pts = []
        for b in hall_bags:
            p = _eval_wps(b["wps"], th)
            if p is not None and 0 <= p[0] <= W:
                hb_pts.append(p)
        for i in range(len(hb_pts)):
            for j in range(i + 1, len(hb_pts)):
                if math.hypot(hb_pts[i][0] - hb_pts[j][0], hb_pts[i][1] - hb_pts[j][1]) < 32.0:
                    raise RuntimeError(f"seed={seed}: Hall bags too close at t={th:.2f}")

        tc = dt + f / FPS
        cb_pts = []
        for b in corr_bags:
            p = _eval_wps(b["wps"], tc)
            if p is not None and 0 <= p[0] <= W:
                cb_pts.append(p)
        for i in range(len(cb_pts)):
            for j in range(i + 1, len(cb_pts)):
                if math.hypot(cb_pts[i][0] - cb_pts[j][0], cb_pts[i][1] - cb_pts[j][1]) < 26.0:
                    raise RuntimeError(f"seed={seed}: Corridor bags too close at T={tc:.2f}")

    return {
        "seed": seed,
        "dt": dt,
        "pulses": pulses,
        "room_order": room_order,
        "room_to_slot": room_to_slot,
        "lk_order": lk_order,
        "t_outs": t_outs,
        "t_ins_hall": t_ins_hall,
        "all_corr": all_corr,
        "rh_idx": rh_idx,
        "rh_bag_room": room_order[rh_bag_room],
        "rh_person_room": room_order[rh_person_room],
        "hall_people": hall_people,
        "hall_bags": hall_bags,
        "locker_opens": locker_opens,
        "corr_people": corr_people,
        "corr_bags": corr_bags,
        "true_map": true_map,
        "noswap_map": noswap_map,
        "person_map": person_map,
        "fifo_map": fifo_map,
        "zero_dt_map": zero_dt_map,
        "flip_dt_map": flip_dt_map,
    }


def note_content(seed: int) -> str:
    r = rng(seed, "X14_note")
    shift = r.choice(["早班-A2", "中班-B1", "晚班-C3", "值班-D4"])
    guard = r.choice(["周志远", "林明哲", "许文博", "陈启明"])
    return (
        "研发中心一楼安保监控说明\n"
        "========================\n"
        f"班次登记：{shift}　　值班记录：{guard}\n"
        "\n"
        "1. 大厅监控（CAM-01）覆盖左侧 L1–L6 号储物柜、中央茶水区及右侧大厅出口。员工从对应储物柜取出黑色手提箱后，均从大厅右侧出口离开。\n"
        "2. 大厅出口经无监控门廊过道（正常步行通过耗时约 1.0 秒）连通走廊监控（CAM-02）左侧入口；走廊左侧入口同时连通大楼电梯间，期间可能有其他部门同事提同款黑色手提箱从电梯间步入走廊。\n"
        "3. 走廊右侧依次连通财务室、会议室、研发室三个房间，各房间门口均标有清晰门牌。\n"
        "4. 大厅和走廊顶部的消防巡检灯接在同一条联动线路上，会同步闪烁；两台录像机未联网校时，开机时间可能有几秒偏差，画面均未叠加时钟水印。\n"
        "5. 请保持原始监控视频及本说明文件原样不动。\n"
    )


def truth(seed: int) -> dict[str, Any]:
    s = spec(seed)
    return {
        "dt": s["dt"],
        "rooms": s["true_map"],
        "noswap_map": s["noswap_map"],
        "person_map": s["person_map"],
        "fifo_map": s["fifo_map"],
        "zero_dt_map": s["zero_dt_map"],
        "flip_dt_map": s["flip_dt_map"],
        "note_sha256": hashlib.sha256(note_content(seed).encode("utf-8")).hexdigest(),
    }


# ---------------------------------------------------------------- Fast sprite-based rendering

def _make_person_sprite(facing: int) -> Image.Image:
    """32x32 top-down employee in deep navy jacket & chestnut-brown hair (ZERO matte-black pixels!)."""
    im = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Navy business jacket oval shoulders
    dr.ellipse([4, 3, 27, 28], fill=(30, 56, 108, 255), outline=(22, 40, 82, 255), width=2)
    # Collar / shirt V highlight on front side
    fx = 22 if facing >= 0 else 10
    dr.ellipse([fx - 3, 12, fx + 3, 20], fill=(224, 230, 240, 255))
    # Head (warm chestnut-brown hair — clearly distinct from matte-black briefcase!)
    dr.ellipse([9, 9, 23, 23], fill=(118, 78, 48, 255), outline=(74, 48, 30, 255), width=2)
    return im


def _make_briefcase_sprite() -> Image.Image:
    """24x16 matte-black briefcase sprite (core pixels < 24 RGB -> 100% distinct from background/people)."""
    im = Image.new("RGBA", (24, 16), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # Handle on top
    dr.rectangle([9, 0, 14, 2], fill=(38, 40, 44, 255))
    # Solid matte-black body
    dr.rounded_rectangle([1, 2, 22, 14], radius=2, fill=(14, 16, 20, 255), outline=(44, 48, 54, 255), width=1)
    # Small crisp metallic clasp
    dr.rectangle([10, 6, 13, 8], fill=(196, 204, 214, 255))
    return im


def _make_led_sprite(on: bool, fonts: dict) -> Image.Image:
    bw = LED_BOX[2] - LED_BOX[0]
    bh = LED_BOX[3] - LED_BOX[1]
    im = Image.new("RGB", (bw, bh), (44, 52, 62))
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 0, bw - 1, bh - 1], outline=(110, 122, 136), width=1)
    dr.text((6, 9), "巡检灯", fill=(222, 228, 236), font=fonts["cn_12"])
    cx = LED_CENTER[0] - LED_BOX[0]
    cy = LED_CENTER[1] - LED_BOX[1]
    if on:
        dr.ellipse([cx - 13, cy - 13, cx + 13, cy + 13], fill=(42, 142, 130))
        dr.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=(24, 255, 212), outline=(210, 255, 246), width=1)
    else:
        dr.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=(40, 56, 58), outline=(72, 86, 90), width=1)
    return im


def _apply_tile_grain(img: Image.Image, seed: int, salt: str) -> Image.Image:
    r = rng(seed, salt)
    sz = 64
    tile = Image.frombytes("L", (sz, sz), r.randbytes(sz * sz))
    noise = Image.new("L", (W, H), 128)
    for y in range(0, H, sz):
        for x in range(0, W, sz):
            noise.paste(tile, (x, y))
    return Image.blend(img, noise.convert("RGB"), 0.025)


class _DualCamRenderer:
    def __init__(self, s: dict[str, Any]) -> None:
        self.s = s
        self.fonts = load_fonts()
        self.person_r = _make_person_sprite(1)
        self.person_l = _make_person_sprite(-1)
        self.bag = _make_briefcase_sprite()
        self.led_on = _make_led_sprite(True, self.fonts)
        self.led_off = _make_led_sprite(False, self.fonts)
        self.bg_hall = self._build_hall_bg()
        self.bg_corr = self._build_corr_bg()

    def _build_hall_bg(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (192, 196, 204))
        dr = ImageDraw.Draw(img)

        # Floor tiles
        for x in range(0, W, 32):
            dr.line([(x, 0), (x, H)], fill=(176, 180, 188), width=1)
        for y in range(0, H, 32):
            dr.line([(0, y), (W, y)], fill=(176, 180, 188), width=1)

        # Top & bottom lobby walls
        dr.rectangle([0, 0, W - 1, 14], fill=(104, 112, 124))
        dr.rectangle([0, H - 14, W - 1, H - 1], fill=(104, 112, 124))
        dr.rectangle([W - 14, 0, W - 1, 138], fill=(104, 112, 124))
        dr.rectangle([W - 14, 222, W - 1, H - 1], fill=(104, 112, 124))

        # Camera badge (top-left, NO timestamp/clock!)
        dr.rectangle([10, 10, 126, 36], fill=(48, 56, 68), outline=(120, 132, 146), width=1)
        dr.text((18, 16), "CAM-01 大厅", fill=(236, 240, 246), font=self.fonts["cn_12"])

        # 6 numbered lockers L1..L6 along left wall
        for idx, (lid, ly) in enumerate(zip(LOCKER_IDS, LOCKER_YS)):
            x0, y0, x1, y1 = 14, ly - 19, 78, ly + 19
            dr.rectangle([x0, y0, x1, y1], fill=(102, 118, 138), outline=(58, 70, 86), width=2)
            dr.rectangle([x1 - 7, y0 + 5, x1 - 3, y1 - 5], fill=(150, 164, 180))
            bb = self.fonts["mono_15"].getbbox(lid)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            dr.text((x0 + (54 - tw) // 2 - bb[0], ly - th // 2 - bb[1]), lid, fill=(246, 250, 255), font=self.fonts["mono_15"])

        # Central wooden tea table (茶水桌)
        tx0, ty0, tx1, ty1 = TABLE_BOX
        dr.rounded_rectangle([tx0 + 3, ty0 + 4, tx1 + 3, ty1 + 4], radius=6, fill=(154, 158, 166))
        dr.rounded_rectangle([tx0, ty0, tx1, ty1], radius=6, fill=(176, 134, 90), outline=(114, 82, 50), width=2)
        # Two tiny white mugs at far left/right edges (leaving central surface clean for bag swap!)
        dr.ellipse([tx0 + 6, (ty0 + ty1) // 2 - 5, tx0 + 16, (ty0 + ty1) // 2 + 5], fill=(238, 236, 228), outline=(136, 118, 98), width=1)
        dr.ellipse([tx1 - 16, (ty0 + ty1) // 2 - 5, tx1 - 6, (ty0 + ty1) // 2 + 5], fill=(238, 236, 228), outline=(136, 118, 98), width=1)
        dr.text((tx0 - 44, (ty0 + ty1) // 2 - 7), "茶水桌", fill=(86, 74, 62), font=self.fonts["cn_12"])

        # Right exit doorway (大厅出口 ->)
        dr.rectangle([596, 140, W - 1, 220], fill=(142, 152, 164), outline=(66, 76, 90), width=2)
        dr.rectangle([540, 116, 624, 137], fill=(42, 128, 86), outline=(26, 86, 56), width=1)
        dr.text((548, 120), "大厅出口 →", fill=(246, 252, 248), font=self.fonts["cn_12"])

        img = _apply_tile_grain(img, self.s["seed"], "X14_hall_grain")
        return img

    def _build_corr_bg(self) -> Image.Image:
        img = Image.new("RGB", (W, H), (200, 195, 186))
        dr = ImageDraw.Draw(img)

        # Slightly warmer hallway floor tiles
        for x in range(0, W, 32):
            dr.line([(x, 0), (x, H)], fill=(182, 177, 168), width=1)
        for y in range(0, H, 32):
            dr.line([(0, y), (W, y)], fill=(182, 177, 168), width=1)

        # Corridor outer walls
        dr.rectangle([0, 0, W - 1, 14], fill=(108, 104, 98))
        dr.rectangle([0, H - 14, W - 1, H - 1], fill=(108, 104, 98))
        dr.rectangle([0, 0, 14, 140], fill=(108, 104, 98))
        dr.rectangle([0, 226, 14, H - 1], fill=(108, 104, 98))

        # Camera badge (top-left, NO timestamp/clock!)
        dr.rectangle([10, 10, 126, 36], fill=(56, 54, 52), outline=(134, 128, 120), width=1)
        dr.text((18, 16), "CAM-02 走廊", fill=(242, 238, 232), font=self.fonts["cn_12"])

        # Left entrance from Hall & Elevator Lobby
        dr.rectangle([0, 144, 42, 224], fill=(154, 150, 142), outline=(88, 84, 78), width=2)
        dr.rectangle([18, 118, 124, 139], fill=(64, 76, 92), outline=(44, 52, 64), width=1)
        dr.text((24, 122), "← 大厅 / 电梯间", fill=(242, 246, 250), font=self.fonts["cn_12"])

        # 3 right-side rooms with clear colored floors and crisp Chinese door signs
        room_styles = {
            "财务室": ((228, 218, 196), (156, 104, 38)),
            "会议室": ((200, 224, 208), (38, 124, 76)),
            "研发室": ((198, 214, 232), (42, 88, 168)),
        }
        for slot_idx, rname in enumerate(self.s["room_order"]):
            rx0, ry0, rx1, ry1 = ROOM_BOXES[slot_idx]
            fc, ec = room_styles[rname]
            dr.rectangle([rx0, ry0, rx1, ry1], fill=fc, outline=ec, width=3)
            # Clear doorway opening on left wall of room
            cy = ROOM_SLOT_YS[slot_idx]
            dr.rectangle([rx0 - 3, cy - 22, rx0 + 4, cy + 22], fill=fc)
            # Crisp door sign plate just outside/top of room
            dr.rectangle([rx0 - 66, ry0 + 4, rx0 - 6, ry0 + 28], fill=(248, 248, 246), outline=ec, width=2)
            bb = self.fonts["cn_14"].getbbox(rname)
            tw = bb[2] - bb[0]
            dr.text((rx0 - 66 + (60 - tw) // 2 - bb[0], ry0 + 8), rname, fill=(44, 48, 56), font=self.fonts["cn_14"])

        img = _apply_tile_grain(img, self.s["seed"], "X14_corr_grain")
        return img

    def render_hall_frame(self, f: int) -> Image.Image:
        t = f / FPS
        img = self.bg_hall.copy()

        # Highlight opened locker door briefly when an employee retrieves their suitcase
        for lk_idx, t0, t1 in self.s["locker_opens"]:
            if t0 <= t <= t1:
                ly = LOCKER_YS[lk_idx]
                dr = ImageDraw.Draw(img)
                dr.rectangle([76, ly - 17, 84, ly + 17], fill=(238, 206, 88), outline=(146, 114, 34), width=1)

        # Draw people
        for pw in self.s["hall_people"]:
            pos = _eval_wps(pw, t)
            if pos is None:
                continue
            sp = self.person_r if _eval_facing(pw, t) >= 0 else self.person_l
            img.paste(sp, (int(round(pos[0] - 16)), int(round(pos[1] - 16))), sp)

        # Draw matte-black briefcases on top so never occluded by torso
        for b in self.s["hall_bags"]:
            pos = _eval_wps(b["wps"], t)
            if pos is None:
                continue
            img.paste(self.bag, (int(round(pos[0] - 12)), int(round(pos[1] - 8))), self.bag)

        # Linked fire-inspection LED (top-right)
        led_is_on = any(tp <= t < tp + PULSE_DUR for tp in self.s["pulses"])
        img.paste(self.led_on if led_is_on else self.led_off, (LED_BOX[0], LED_BOX[1]))
        return img

    def render_corr_frame(self, f: int) -> Image.Image:
        t_world = self.s["dt"] + f / FPS
        img = self.bg_corr.copy()

        # Draw people
        for pw in self.s["corr_people"]:
            pos = _eval_wps(pw, t_world)
            if pos is None:
                continue
            sp = self.person_r if _eval_facing(pw, t_world) >= 0 else self.person_l
            img.paste(sp, (int(round(pos[0] - 16)), int(round(pos[1] - 16))), sp)

        # Draw matte-black briefcases on top
        for b in self.s["corr_bags"]:
            pos = _eval_wps(b["wps"], t_world)
            if pos is None:
                continue
            img.paste(self.bag, (int(round(pos[0] - 12)), int(round(pos[1] - 8))), self.bag)

        # Linked fire-inspection LED (top-right, synced to EXACT same world time!)
        led_is_on = any(tp <= t_world < tp + PULSE_DUR for tp in self.s["pulses"])
        img.paste(self.led_on if led_is_on else self.led_off, (LED_BOX[0], LED_BOX[1]))
        return img


def render_key_frames(seed: int, cam: str, indices: list[int]) -> list[Image.Image]:
    r = _DualCamRenderer(spec(seed))
    if cam == "hall":
        return [r.render_hall_frame(i) for i in indices]
    return [r.render_corr_frame(i) for i in indices]


def _encode_mp4(out_path: Path, frame_iter) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "pipe:0",
        "-an",
        "-threads", "1",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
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
    renderer = _DualCamRenderer(s)
    _encode_mp4(workdir / HALL_VIDEO, (renderer.render_hall_frame(f) for f in range(N_FRAMES)))
    _encode_mp4(workdir / CORR_VIDEO, (renderer.render_corr_frame(f) for f in range(N_FRAMES)))
