"""Independent reference solution for X14 (video_dual_cam_handoff).

Reads ONLY from workdir (大厅监控.mp4, 走廊监控.mp4, 安保说明.txt). ZERO imports from gen.py!

Pipeline (pure Python 3.10+ stdlib + PIL + ffmpeg/ffprobe):
  1. Probe both videos via ffprobe and stream RGB24 frames via ffmpeg.
  2. Auto-detect locker vertical positions (L1..L6) from Hall frame 0, and auto-detect
     the 3 room vertical bands + read their Chinese door signs (财务室/会议室/研发室)
     from Corridor frame 0 via self-contained CJK phrase template matching.
  3. Extract top-right fire-inspection cyan-green LED pulse time-series in both videos,
     compute exact lag via cross-correlation + pulse centroid alignment -> exact Δt.
  4. Segment matte-black briefcases on every frame via fast C-level max(R, G, B) thresholding
     (completely ignoring navy jackets, chestnut hair, and floor/table/room pixels).
  5. Track every Hall briefcase continuously from its initial locker (L1..L6) through the
     central tea-table swap to Hall exit (interpolating exact exit time t_exit_hall).
  6. Track every Corridor briefcase continuously from Corridor entrance (interpolating exact
     entry time t_enter_corr) to its FINAL resting room (automatically ignoring empty-handed
     employees leaving a room!).
  7. Map each Hall briefcase to its Corridor briefcase via t_corr_exp = t_exit_hall + 1.0 - Δt
     (cleanly rejecting elevator-lobby decoys) and write 交接追踪.txt.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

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

ROOM_NAMES = ("财务室", "会议室", "研发室")
LOCKER_IDS = ("L1", "L2", "L3", "L4", "L5", "L6")


def _find_cn_font() -> str:
    for p in CN_FONT_CANDIDATES:
        if os.path.isfile(p):
            return p
    raise RuntimeError("No CJK font found")


def _ffprobe_video(path: Path) -> tuple[int, int, float]:
    p = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(p.stdout)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    return w, h, float(num) / float(den)


def _iter_frames(path: Path, w: int, h: int):
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-an",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    frame_bytes = w * h * 3
    idx = 0
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            yield idx, Image.frombytes("RGB", (w, h), buf)
            idx += 1
    finally:
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        proc.wait()


# ---------------------------------------------------------------- Scene auto-discovery

def _detect_lockers_y(frame0: Image.Image) -> list[float]:
    """Detect the 6 vertical locker centers on the left wall of Hall frame 0."""
    w, h = frame0.size
    strip = frame0.crop((18, 36, 74, h - 20))
    sw, sh = strip.size
    raw = strip.tobytes()
    row_score = []
    for y in range(sh):
        cnt = 0
        for x in range(sw):
            i = (y * sw + x) * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            # Blue-gray metallic locker body
            if b > r + 15 and 80 < b < 170 and r < 130:
                cnt += 1
        row_score.append(cnt)

    bands: list[tuple[int, int]] = []
    in_b = False
    y0 = 0
    for y, c in enumerate(row_score):
        if c >= 18 and not in_b:
            y0 = y
            in_b = True
        elif c < 18 and in_b:
            if y - y0 >= 16:
                bands.append((36 + y0, 36 + y))
            in_b = False
    if in_b and sh - y0 >= 16:
        bands.append((36 + y0, 36 + sh))

    if len(bands) == 6:
        return [(a + b) * 0.5 for a, b in bands]
    # Fallback uniform division over locker span if compression merges borders
    if bands:
        top = bands[0][0]
        bot = bands[-1][1]
        step = (bot - top) / 6.0
        return [top + (k + 0.5) * step for k in range(6)]
    return [64.0, 112.0, 160.0, 208.0, 256.0, 304.0]


def _detect_rooms(frame0: Image.Image) -> list[tuple[str, int, int]]:
    """Detect the 3 right-side rooms and OCR their Chinese door signs (财务室/会议室/研发室)."""
    w, h = frame0.size
    # Locate the 3 white door sign plates along x in [396..466]
    strip = frame0.crop((400, 40, 464, h - 24))
    sw, sh = strip.size
    raw = strip.tobytes()
    bright_rows = []
    for y in range(sh):
        cnt = 0
        for x in range(sw):
            i = (y * sw + x) * 3
            if raw[i] > 225 and raw[i + 1] > 225 and raw[i + 2] > 225:
                cnt += 1
        bright_rows.append(cnt)

    plates: list[tuple[int, int]] = []
    in_p = False
    py0 = 0
    for y, c in enumerate(bright_rows):
        if c >= 22 and not in_p:
            py0 = y
            in_p = True
        elif c < 22 and in_p:
            if y - py0 >= 12:
                plates.append((40 + py0, 40 + y))
            in_p = False
    if in_p and sh - py0 >= 12:
        plates.append((40 + py0, 40 + sh))

    # Build CJK templates for the 3 room names
    font = ImageFont.truetype(_find_cn_font(), 36)
    tmpls: dict[str, Image.Image] = {}
    for rn in ROOM_NAMES:
        c = Image.new("L", (200, 64), 255)
        ImageDraw.Draw(c).text((12, 10), rn, fill=0, font=font)
        bb = ImageOps.invert(c).getbbox()
        crop = c.crop(bb).resize((54, 18), Image.Resampling.BILINEAR)
        tmpls[rn] = crop

    # Score each plate against the 3 room templates and assign optimal 1-to-1 permutation
    if len(plates) != 3:
        plates = [(52, 76), (146, 170), (240, 264)]

    scores: list[dict[str, float]] = []
    for py0, py1 in plates:
        roi = frame0.crop((404, py0 + 2, 460, py1 - 2)).convert("L")
        lo, hi = roi.getextrema()
        if hi > lo + 20:
            roi = roi.point(lambda v: max(0, min(255, int(round((v - lo) * 255.0 / (hi - lo))))))
        inv = roi.point(lambda v: 255 if v < 165 else 0)
        bb = inv.getbbox()
        if bb:
            tight = roi.crop(bb).resize((54, 18), Image.Resampling.BILINEAR)
        else:
            tight = roi.resize((54, 18), Image.Resampling.BILINEAR)
        sc = {}
        for rn, tmpl in tmpls.items():
            sc[rn] = float(ImageStat.Stat(ImageChops.difference(tight, tmpl)).rms[0])
        scores.append(sc)

    perms = [
        (ROOM_NAMES[0], ROOM_NAMES[1], ROOM_NAMES[2]),
        (ROOM_NAMES[0], ROOM_NAMES[2], ROOM_NAMES[1]),
        (ROOM_NAMES[1], ROOM_NAMES[0], ROOM_NAMES[2]),
        (ROOM_NAMES[1], ROOM_NAMES[2], ROOM_NAMES[0]),
        (ROOM_NAMES[2], ROOM_NAMES[0], ROOM_NAMES[1]),
        (ROOM_NAMES[2], ROOM_NAMES[1], ROOM_NAMES[0]),
    ]
    best_perm = min(perms, key=lambda p: scores[0][p[0]] + scores[1][p[1]] + scores[2][p[2]])

    # Room vertical bands derived from plate tops (each room extends ~88px downward from plate top)
    out: list[tuple[str, int, int]] = []
    for idx, (py0, _py1) in enumerate(plates):
        y_start = py0 - 8
        y_end = (plates[idx + 1][0] - 8) if idx < 2 else (h - 14)
        out.append((best_perm[idx], y_start, y_end))
    return out


# ---------------------------------------------------------------- Fast LED & Briefcase Detection

def _measure_led(frame: Image.Image) -> float:
    """Measure bright cyan-green fire-inspection LED intensity in top-right corner."""
    w, _ = frame.size
    roi = frame.crop((w - 92, 6, w - 6, 48))
    raw = roi.tobytes()
    cnt = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        if g > 190 and b > 160 and r < 110:
            cnt += 1
    return float(cnt)


def _detect_briefcases(frame: Image.Image, x_min: int, x_max: int, y_min: int, y_max: int) -> list[tuple[float, float]]:
    """Segment matte-black briefcases via C-level max(R, G, B) < 42 inside ROI."""
    roi = frame.crop((x_min, y_min, x_max, y_max))
    # Downsample 2x for ultra-fast connected-component blob finding
    rw, rh = roi.width // 2, roi.height // 2
    small = roi.resize((rw, rh), Image.Resampling.BILINEAR)
    r_ch, g_ch, b_ch = small.split()
    mx = ImageChops.lighter(ImageChops.lighter(r_ch, g_ch), b_ch)
    # Matte-black core (< 44 after 2x bilinear + H.264)
    bmask = mx.point(lambda v: 255 if v < 44 else 0)
    raw = bmask.tobytes()

    visited = bytearray(rw * rh)
    blobs: list[tuple[float, float]] = []
    pos = 0
    while True:
        idx = raw.find(b"\xff", pos)
        if idx < 0:
            break
        pos = idx + 1
        if visited[idx]:
            continue
        q = deque([idx])
        visited[idx] = 1
        sx = sy = cnt = 0
        while q:
            cur = q.popleft()
            x = cur % rw
            y = cur // rw
            sx += x
            sy += y
            cnt += 1
            if x > 0 and raw[cur - 1] and not visited[cur - 1]:
                visited[cur - 1] = 1
                q.append(cur - 1)
            if x + 1 < rw and raw[cur + 1] and not visited[cur + 1]:
                visited[cur + 1] = 1
                q.append(cur + 1)
            if y > 0 and raw[cur - rw] and not visited[cur - rw]:
                visited[cur - rw] = 1
                q.append(cur - rw)
            if y + 1 < rh and raw[cur + rw] and not visited[cur + rw]:
                visited[cur + rw] = 1
                q.append(cur + rw)
        # A 22x14 briefcase at 2x downsample is ~30..75 pixels (reject tiny 1..7px noise)
        if 10 <= cnt <= 140:
            cx = x_min + (sx / cnt + 0.5) * 2.0
            cy = y_min + (sy / cnt + 0.5) * 2.0
            blobs.append((cx, cy))
    return blobs


# ---------------------------------------------------------------- LED Sync Calibration

def _extract_pulse_centers(sig: list[float], fps: float) -> list[float]:
    peak = max(sig) if sig else 0.0
    if peak < 20.0:
        return []
    thresh = peak * 0.45
    pulses: list[float] = []
    in_p = False
    wsum = tsum = 0.0
    for f, v in enumerate(sig):
        if v >= thresh:
            in_p = True
            wsum += v
            tsum += v * (f / fps)
        elif in_p:
            pulses.append(tsum / wsum)
            in_p = False
            wsum = tsum = 0.0
    if in_p and wsum > 0:
        pulses.append(tsum / wsum)
    return pulses


def _estimate_camera_offset(hall_led: list[float], corr_led: list[float], fps: float) -> float:
    """Estimate Δt = t_hall - t_corr (Corridor start time relative to Hall start time)."""
    n_h = len(hall_led)
    n_c = len(corr_led)
    max_lag = int(round(6.5 * fps))
    best_lag = 0
    best_score = -1.0
    for lag in range(-max_lag, max_lag + 1):
        # lag = f_hall - f_corr -> f_corr = f_hall - lag
        sc = 0.0
        f0 = max(0, lag)
        f1 = min(n_h, n_c + lag)
        for fh in range(f0, f1):
            sc += hall_led[fh] * corr_led[fh - lag]
        if sc > best_score:
            best_score = sc
            best_lag = lag

    coarse_dt = best_lag / fps

    # Refine to sub-frame precision using matched pulse centroids
    hp = _extract_pulse_centers(hall_led, fps)
    cp = _extract_pulse_centers(corr_led, fps)
    diffs: list[float] = []
    for th in hp:
        best_c = min(cp, key=lambda tc: abs((th - tc) - coarse_dt)) if cp else None
        if best_c is not None and abs((th - best_c) - coarse_dt) < 0.35:
            diffs.append(th - best_c)
    if diffs:
        return sum(diffs) / len(diffs)
    return coarse_dt


# ---------------------------------------------------------------- Multi-Object Briefcase Tracker

def _track_briefcases(
    per_frame_dets: list[list[tuple[float, float]]],
    fps: float,
    max_dist: float = 34.0,
    max_gap: int = 3,
) -> list[list[tuple[int, float, float]]]:
    """Simple, exact nearest-neighbor tracker for well-separated briefcases."""
    active: list[dict[str, Any]] = []
    finished: list[list[tuple[int, float, float]]] = []

    for f, dets in enumerate(per_frame_dets):
        # Greedy globally closest matching between active tracks and current detections
        pairs: list[tuple[float, int, int]] = []
        for ti, tr in enumerate(active):
            lf, lx, ly = tr["pts"][-1]
            # Extrapolate slightly using recent velocity
            if len(tr["pts"]) >= 2:
                pf, px, py = tr["pts"][-2]
                df = max(1, lf - pf)
                dt_f = f - lf
                pred_x = lx + (lx - px) / df * dt_f
                pred_y = ly + (ly - py) / df * dt_f
            else:
                pred_x, pred_y = lx, ly
            for di, (dx, dy) in enumerate(dets):
                dist = math.hypot(dx - pred_x, dy - pred_y)
                if dist <= max_dist * (1.0 + 0.3 * (f - lf - 1)):
                    pairs.append((dist, ti, di))
        pairs.sort(key=lambda x: x[0])

        used_t: set[int] = set()
        used_d: set[int] = set()
        for _dist, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            dx, dy = dets[di]
            active[ti]["pts"].append((f, dx, dy))
            active[ti]["last_f"] = f

        still_active: list[dict[str, Any]] = []
        for ti, tr in enumerate(active):
            if f - tr["last_f"] <= max_gap:
                still_active.append(tr)
            else:
                finished.append(tr["pts"])
        active = still_active

        for di, (dx, dy) in enumerate(dets):
            if di not in used_d:
                active.append({"pts": [(f, dx, dy)], "last_f": f})

    for tr in active:
        finished.append(tr["pts"])

    # Keep genuine trajectories (>= 15 frames)
    return [pts for pts in finished if len(pts) >= 15]


def _interp_x_crossing(pts: list[tuple[int, float, float]], target_x: float, fps: float) -> float:
    """Find exact time (seconds) when trajectory crosses target_x (linearly interpolated or extrapolated)."""
    for (f0, x0, _), (f1, x1, _) in zip(pts, pts[1:]):
        if (x0 <= target_x <= x1) or (x1 <= target_x <= x0):
            if abs(x1 - x0) < 1e-6:
                return f0 / fps
            u = (target_x - x0) / (x1 - x0)
            return (f0 + u * (f1 - f0)) / fps
    # Extrapolate cleanly from endpoint nearest target_x
    if abs(pts[0][1] - target_x) < abs(pts[-1][1] - target_x):
        f0, x0, _ = pts[0]
        f1, x1, _ = pts[min(4, len(pts) - 1)]
    else:
        f0, x0, _ = pts[max(0, len(pts) - 5)]
        f1, x1, _ = pts[-1]
    vx = (x1 - x0) / max(1e-6, (f1 - f0) / fps)
    if abs(vx) < 10.0:
        return f1 / fps
    return f0 / fps + (target_x - x0) / vx


def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    hall_path = workdir / "大厅监控.mp4"
    corr_path = workdir / "走廊监控.mp4"

    wh, hh, fps_h = _ffprobe_video(hall_path)
    wc, hc, fps_c = _ffprobe_video(corr_path)

    # Pass 1: Stream Hall frames
    hall_led: list[float] = []
    hall_dets: list[list[tuple[float, float]]] = []
    locker_ys: list[float] = []
    for f, img in _iter_frames(hall_path, wh, hh):
        if f == 0:
            locker_ys = _detect_lockers_y(img)
        hall_led.append(_measure_led(img))
        hall_dets.append(_detect_briefcases(img, 78, wh - 2, 36, hh - 18))

    # Pass 2: Stream Corridor frames
    corr_led: list[float] = []
    corr_dets: list[list[tuple[float, float]]] = []
    rooms: list[tuple[str, int, int]] = []
    for f, img in _iter_frames(corr_path, wc, hc):
        if f == 0:
            rooms = _detect_rooms(img)
        corr_led.append(_measure_led(img))
        corr_dets.append(_detect_briefcases(img, 2, wc - 8, 36, hc - 18))

    # 1) Synchronize camera clocks via linked fire-inspection LED pulses
    dt = _estimate_camera_offset(hall_led, corr_led, fps_h)

    # 2) Track all 6 briefcases in Hall (from initial locker -> across tea table -> to Hall exit)
    hall_tracks = _track_briefcases(hall_dets, fps_h, max_dist=34.0, max_gap=3)
    hall_bags: list[dict[str, Any]] = []
    for pts in hall_tracks:
        # Genuine Hall briefcase starts near locker column (x < 140) and leaves at right exit (x > 550)
        if pts[0][1] < 140.0 and pts[-1][1] > 550.0:
            init_y = pts[0][2]
            lk_idx = min(range(len(locker_ys)), key=lambda k: abs(locker_ys[k] - init_y))
            # Bag crosses x=624 when person crosses exit threshold x=610
            t_exit = _interp_x_crossing(pts, 624.0, fps_h)
            hall_bags.append({"locker": LOCKER_IDS[lk_idx], "t_exit": t_exit})

    # 3) Track all briefcases in Corridor (from left entrance -> final resting room!)
    corr_tracks = _track_briefcases(corr_dets, fps_c, max_dist=36.0, max_gap=3)
    corr_bags: list[dict[str, Any]] = []
    for pts in corr_tracks:
        # Genuine Corridor briefcase enters from left (x < 95) and ends inside one of the right rooms (x > 470)
        if pts[0][1] < 95.0 and pts[-1][1] > 470.0:
            # Bag crosses x=40 when person crosses corridor entry threshold x=26
            t_enter = _interp_x_crossing(pts, 40.0, fps_c)
            end_y = pts[-1][2]
            dest_room = min(rooms, key=lambda rm: abs((rm[1] + rm[2]) * 0.5 - end_y))[0]
            corr_bags.append({"t_enter": t_enter, "room": dest_room})

    # 4) Cross-camera time matching: t_corr_exp = t_exit_hall + 1.0 - dt
    room_map: dict[str, list[str]] = {rn: [] for rn in ROOM_NAMES}
    used_corr: set[int] = set()
    # Match globally by smallest time residual
    cands: list[tuple[float, int, int]] = []
    for hi, hb in enumerate(hall_bags):
        t_exp = hb["t_exit"] + 1.0 - dt
        for ci, cb in enumerate(corr_bags):
            err = abs(cb["t_enter"] - t_exp)
            if err < 0.75:
                cands.append((err, hi, ci))
    cands.sort(key=lambda x: x[0])

    matched_h: set[int] = set()
    for _err, hi, ci in cands:
        if hi in matched_h or ci in used_corr:
            continue
        matched_h.add(hi)
        used_corr.add(ci)
        room_map[corr_bags[ci]["room"]].append(hall_bags[hi]["locker"])

    for rn in ROOM_NAMES:
        room_map[rn].sort()

    def _fmt(lst: list[str]) -> str:
        return ", ".join(lst) if lst else "无"

    dt_str = f"{dt:+.1f}"
    out = (
        f"走廊机位晚启动秒数：{dt_str}\n"
        f"财务室：{_fmt(room_map['财务室'])}\n"
        f"会议室：{_fmt(room_map['会议室'])}\n"
        f"研发室：{_fmt(room_map['研发室'])}\n"
    )
    (workdir / "交接追踪.txt").write_text(out, encoding="utf-8")
