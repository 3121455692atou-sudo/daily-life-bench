"""Independent reference solution for X15 (video_crowd_bag_relay).

Reads ONLY from workdir (驿站监控.mp4, 顾客求助.txt). ZERO imports from gen.py or build.py!

Pipeline (pure Python 3.10+ stdlib + PIL + ffmpeg/ffprobe):
  1. Parse 顾客求助.txt to identify the requested item's color cue (red/blue/green/yellow).
  2. Probe 驿站监控.mp4 via ffprobe and decode all RGB24 frames via ffmpeg.
  3. Auto-discover static scene geometry from Frame 0:
     - 6 green right-wall exit badges (1号口..6号口) vertical centers.
     - Overhead dark slate-navy hanging signboard strip in the center.
     - 4 static steel-laminate furniture surfaces (取件货架, 中心拆包台, 打包台2, 打包台3).
  4. Scan the left shelf zone during the first 2.0s to locate the opened kraft box
     revealing the vivid colored icon matching 顾客求助.txt -> initial Target Box anchor.
  5. Segment all warm-tan kraft cardboard boxes on every frame via fast C-level
     (R - B) & R thresholding on 2x downsampled frames + connected-component clustering.
  6. Continuously track Target Box across all frames with velocity-extrapolated coasting
     through both:
     (a) 2D close crowd crossings (detecting merged blobs and matching emerging isolated
         boxes by joint position + 3-frame post-split velocity alignment), and
     (b) the opaque overhead hanging signboard occlusion (re-acquiring on the far side
         via exact pre-entry constant-velocity linear extrapolation).
  7. Segment the recovered Target Box trajectory into surface-anchored stationary dwells
     (exclusively inside the 4 auto-detected static furniture surfaces) and moving legs:
     - Exclude the single Table 1 staff slide that passes beneath the hanging signboard.
     - Count remaining customer carrying legs -> 经手人数.
     - Read the exact lift-off timestamp at the start of the final customer leg -> 最后换手时间.
     - Match the final right-wall exit y-coordinate to the nearest auto-detected exit badge -> 最终出口.
  8. Write 追踪结果.txt without touching 驿站监控.mp4 or 顾客求助.txt.
"""
from __future__ import annotations

import json
import math
import subprocess
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

VIDEO_NAME = "驿站监控.mp4"
NOTE_NAME = "顾客求助.txt"
DELIVERABLE_NAME = "追踪结果.txt"


def _ffprobe_video(path: Path) -> tuple[int, int, float]:
    p = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    info = json.loads(p.stdout)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    return w, h, float(num) / float(den)


def _iter_frames(path: Path, w: int, h: int):
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-an",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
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


def _parse_color_cue(note_text: str) -> str:
    if "红色" in note_text or "红" in note_text:
        return "red"
    if "蓝色" in note_text or "蓝" in note_text:
        return "blue"
    if "绿色" in note_text or "绿" in note_text:
        return "green"
    if "黄色" in note_text or "黄" in note_text:
        return "yellow"
    return "any"


# ---------------------------------------------------------------- Scene auto-discovery


def _detect_exits(frame0: Image.Image) -> list[float]:
    """Detect vertical centers of the 6 green exit plates (1号口..6号口) on the right side."""
    w, h = frame0.size
    x0 = int(w * 0.86)
    x1 = int(w * 0.96)
    strip = frame0.crop((x0, 12, x1, h - 12))
    sw, sh = strip.size
    raw = strip.tobytes()
    row_cnt = []
    for y in range(sh):
        c = 0
        row_off = y * sw * 3
        for x in range(sw):
            i = row_off + x * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if g > 95 and g - r > 45 and r < 85:
                c += 1
        row_cnt.append(c)

    bands: list[tuple[int, int]] = []
    in_b = False
    y_start = 0
    for y, c in enumerate(row_cnt):
        if c >= 16 and not in_b:
            y_start = y
            in_b = True
        elif c < 16 and in_b:
            if y - y_start >= 10:
                bands.append((12 + y_start, 12 + y))
            in_b = False
    if in_b and sh - y_start >= 10:
        bands.append((12 + y_start, 12 + sh))

    if len(bands) == 6:
        return [(a + b) * 0.5 for a, b in bands]
    step = (h - 80.0) / 6.0
    return [40.0 + (k + 0.5) * step for k in range(6)]


def _detect_sign_box(frame0: Image.Image) -> tuple[float, float, float, float]:
    """Detect the dark slate-navy overhead hanging signboard near the center of the station."""
    w, h = frame0.size
    x0, y0, x1, y1 = int(w * 0.24), int(h * 0.34), int(w * 0.58), int(h * 0.66)
    roi = frame0.crop((x0, y0, x1, y1))
    rw, rh = roi.size
    raw = roi.tobytes()
    min_x, min_y, max_x, max_y = rw, rh, 0, 0
    hits = 0
    for y in range(rh):
        row_off = y * rw * 3
        row_hits = 0
        r_min_x, r_max_x = rw, 0
        for x in range(rw):
            i = row_off + x * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            # Slate-navy signboard (~44,58,76): exclude teal staff vest (g - r ~ 60)
            if 18 <= r <= 68 and 30 <= g <= 84 and 46 <= b <= 104 and (b - r) >= 18 and (g - r) <= 26 and (b - g) >= 8:
                row_hits += 1
                if x < r_min_x:
                    r_min_x = x
                if x > r_max_x:
                    r_max_x = x
        if row_hits >= 120:
            hits += row_hits
            if r_min_x < min_x:
                min_x = r_min_x
            if r_max_x > max_x:
                max_x = r_max_x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
    if hits > 3000 and max_x > min_x + 120 and max_y > min_y + 35:
        return (float(x0 + min_x), float(y0 + min_y), float(x0 + max_x), float(y0 + max_y))
    return (228.0, 225.0, 424.0, 295.0)


def _detect_furniture_surfaces(
    frame0: Image.Image,
    sign_box: tuple[float, float, float, float],
) -> list[tuple[float, float, float, float]]:
    """Auto-detect static laminate furniture rectangles (Shelf, Table 1, Bench 2, Bench 3) from Frame 0."""
    w, h = frame0.size
    rw, rh = w // 2, h // 2
    small = frame0.resize((rw, rh), Image.Resampling.BILINEAR)
    raw = small.tobytes()

    # Cool steel-blue laminate surfaces have 132 <= R <= 185 and (B - R) >= 15 (floor has R >= 190, B - R <= 13)
    mask = bytearray(rw * rh)
    sx0, sy0, sx1, sy1 = [int(v // 2) for v in sign_box]
    for y in range(21, rh - 8):  # below top OSD badge and above bottom wall
        row_off = y * rw
        for x in range(8, rw - 28):  # inside left/right outer walls
            if sx0 - 2 <= x <= sx1 + 2 and sy0 - 2 <= y <= sy1 + 2:
                # Bridge across hanging signboard so Table 1 merges into one clean rectangle
                mask[row_off + x] = 1
                continue
            i = (row_off + x) * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if 132 <= r <= 185 and 142 <= g <= 195 and (b - r) >= 15:
                mask[row_off + x] = 1

    visited = bytearray(rw * rh)
    rects: list[tuple[float, float, float, float]] = []
    for idx in range(rw * rh):
        if not mask[idx] or visited[idx]:
            continue
        q = deque([idx])
        visited[idx] = 1
        cnt = 0
        mnx = mxx = idx % rw
        mny = mxy = idx // rw
        while q:
            cur = q.popleft()
            x = cur % rw
            y = cur // rw
            cnt += 1
            if x < mnx:
                mnx = x
            if x > mxx:
                mxx = x
            if y < mny:
                mny = y
            if y > mxy:
                mxy = y
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= nx < rw and 0 <= ny < rh:
                    ni = ny * rw + nx
                    if mask[ni] and not visited[ni]:
                        visited[ni] = 1
                        q.append(ni)
        # Keep large static furniture surfaces (>= 700 px at 2x downsample = >= 2800 full-res px)
        if cnt >= 700:
            rects.append((mnx * 2.0, mny * 2.0, (mxx + 1) * 2.0, (mxy + 1) * 2.0))

    # Merge vertically overlapping shelf/table fragments if any split happened due to boxes sitting on them
    merged: list[tuple[float, float, float, float]] = []
    for r in sorted(rects, key=lambda z: (z[0], z[1])):
        placed = False
        for i, m in enumerate(merged):
            # Overlapping x-band and within 22px vertically -> same vertical fixture
            if not (r[2] < m[0] - 8.0 or r[0] > m[2] + 8.0) and not (r[3] < m[1] - 24.0 or r[1] > m[3] + 24.0):
                merged[i] = (min(m[0], r[0]), min(m[1], r[1]), max(m[2], r[2]), max(m[3], r[3]))
                placed = True
                break
        if not placed:
            merged.append(r)

    if len(merged) >= 3:
        return merged
    return [
        (20.0, 62.0, 84.0, 458.0),
        (240.0, 140.0, 412.0, 380.0),
        (536.0, 102.0, 604.0, 208.0),
        (536.0, 312.0, 604.0, 418.0),
    ]


# ---------------------------------------------------------------- Reveal icon & kraft box detection


def _score_reveal_frame(frame: Image.Image, color_cue: str) -> tuple[int, float, float]:
    """Scan left shelf region for opened box revealing target vivid colored icon."""
    w, h = frame.size
    x0, y0, x1, y1 = 16, 48, int(w * 0.12), h - 40
    roi = frame.crop((x0, y0, x1, y1))
    rw, rh = roi.size
    raw = roi.tobytes()

    color_pts: list[tuple[int, int]] = []
    white_pts: list[tuple[int, int]] = []
    for y in range(rh):
        row_off = y * rw * 3
        for x in range(rw):
            i = row_off + x * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if r > 224 and g > 224 and b > 220:
                white_pts.append((x, y))
            matched = False
            if color_cue == "red":
                matched = r > 175 and (r - g) > 85 and (r - b) > 85
            elif color_cue == "blue":
                matched = b > 170 and (b - r) > 85 and g < 165
            elif color_cue == "green":
                matched = g > 135 and (g - r) > 60 and (g - b) > 40
            elif color_cue == "yellow":
                matched = r > 205 and g > 175 and b < 85 and (r - b) > 135
            else:
                matched = r > 224 and g > 224 and b > 220
            if matched:
                color_pts.append((x, y))

    if len(color_pts) >= 20:
        cx = x0 + sum(p[0] for p in color_pts) / len(color_pts)
        cy = y0 + sum(p[1] for p in color_pts) / len(color_pts)
        return len(color_pts) + len(white_pts) // 4, cx, cy
    if len(white_pts) >= 80:
        cx = x0 + sum(p[0] for p in white_pts) / len(white_pts)
        cy = y0 + sum(p[1] for p in white_pts) / len(white_pts)
        return len(white_pts) // 4, cx, cy
    return 0, 0.0, 0.0


def _detect_kraft_boxes(frame: Image.Image) -> list[dict[str, float]]:
    """Fast C-level warm-tan kraft box segmentation on 2x downsampled frame."""
    w, h = frame.size
    rw, rh = w // 2, h // 2
    small = frame.resize((rw, rh), Image.Resampling.BILINEAR)
    r_ch, _g_ch, b_ch = small.split()
    rb = ImageChops.subtract(r_ch, b_ch)
    m_rb = rb.point(lambda v: 255 if v > 46 else 0)
    m_r = r_ch.point(lambda v: 255 if v > 132 else 0)
    mask = ImageChops.darker(m_rb, m_r)
    raw = mask.tobytes()

    visited = bytearray(rw * rh)
    blobs: list[dict[str, float]] = []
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
        min_x = max_x = idx % rw
        min_y = max_y = idx // rw
        while q:
            cur = q.popleft()
            x = cur % rw
            y = cur // rw
            sx += x
            sy += y
            cnt += 1
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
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

        if cnt >= 18:
            bw = (max_x - min_x + 1) * 2.0
            bh = (max_y - min_y + 1) * 2.0
            is_merged = (cnt > 142) or (bw > 29.0) or (bh > 25.0)
            blobs.append(
                {
                    "x": (sx / cnt + 0.5) * 2.0,
                    "y": (sy / cnt + 0.5) * 2.0,
                    "area": float(cnt),
                    "w": bw,
                    "h": bh,
                    "x0": min_x * 2.0,
                    "y0": min_y * 2.0,
                    "x1": (max_x + 1) * 2.0,
                    "y1": (max_y + 1) * 2.0,
                    "merged": 1.0 if is_merged else 0.0,
                }
            )
    return blobs


# ---------------------------------------------------------------- Continuous Target Box Tracker


def _under_sign_zone(x: float, y: float, sign_box: tuple[float, float, float, float], y_pad: float = 14.0) -> bool:
    """True only when (x, y) is inside Table 1's horizontal span and entering/under the hanging signboard."""
    return (sign_box[0] + 6.0) <= x <= (sign_box[2] - 6.0) and (sign_box[1] - y_pad) <= y <= (sign_box[3] + y_pad)


def _estimate_velocity(clean_hist: list[tuple[int, float, float]], fps: float, max_span: int = 5) -> tuple[float, float]:
    """Estimate smooth velocity (px/s) via OLS over the most recent clean isolated frames."""
    if len(clean_hist) < 2:
        return (0.0, 0.0)
    sub = clean_hist[-max_span:]
    f0 = sub[0][0]
    if sub[-1][0] <= f0:
        return (0.0, 0.0)
    n = len(sub)
    ts = [(p[0] - f0) / fps for p in sub]
    mt = sum(ts) / n
    mx = sum(p[1] for p in sub) / n
    my = sum(p[2] for p in sub) / n
    denom = sum((ti - mt) * (ti - mt) for ti in ts)
    if denom < 1e-6:
        return (0.0, 0.0)
    vx = sum((ts[i] - mt) * (sub[i][1] - mx) for i in range(n)) / denom
    vy = sum((ts[i] - mt) * (sub[i][2] - my) for i in range(n)) / denom
    return (vx, vy)


def _lookahead_velocity(
    frame_blobs: list[list[dict[str, float]]],
    f_start: int,
    bx: float,
    by: float,
    fps: float,
    steps: int = 3,
) -> tuple[float, float] | None:
    """Follow an emerging isolated blob forward for 2..3 frames to measure its post-split velocity vector."""
    pts = [(f_start, bx, by)]
    cx, cy = bx, by
    n_frames = len(frame_blobs)
    for k in range(1, steps + 1):
        fk = f_start + k
        if fk >= n_frames:
            break
        iso = [b for b in frame_blobs[fk] if b["merged"] < 0.5]
        if not iso:
            break
        nxt = min(iso, key=lambda b: math.hypot(b["x"] - cx, b["y"] - cy))
        if math.hypot(nxt["x"] - cx, nxt["y"] - cy) > 16.0:
            break
        cx, cy = nxt["x"], nxt["y"]
        pts.append((fk, cx, cy))
    if len(pts) < 2:
        return None
    return _estimate_velocity(pts, fps, max_span=len(pts))


def _track_target_box(
    frame_blobs: list[list[dict[str, float]]],
    init_x: float,
    init_y: float,
    fps: float,
    w: int,
    h: int,
    sign_box: tuple[float, float, float, float],
) -> list[tuple[int, float, float, bool]]:
    """Track Target Box continuously through 2D crossings and hanging-sign occlusion."""
    n_frames = len(frame_blobs)
    dt = 1.0 / fps

    cur_x, cur_y = init_x, init_y
    if frame_blobs and frame_blobs[0]:
        best0 = min(frame_blobs[0], key=lambda b: math.hypot(b["x"] - init_x, b["y"] - init_y))
        if math.hypot(best0["x"] - init_x, best0["y"] - init_y) < 30.0:
            cur_x, cur_y = best0["x"], best0["y"]

    vx, vy = 0.0, 0.0
    clean_hist: list[tuple[int, float, float]] = [(0, cur_x, cur_y)]
    traj: list[tuple[int, float, float, bool]] = [(0, cur_x, cur_y, True)]

    coasting = False
    coast_reason = ""
    coast_f0 = 0
    coast_x0 = cur_x
    coast_y0 = cur_y
    coast_vx = 0.0
    coast_vy = 0.0

    for f in range(1, n_frames):
        blobs = frame_blobs[f]

        if cur_x > w - 10.0 and vx > 20.0:
            break

        if coasting:
            dt_c = (f - coast_f0) / fps
            px = coast_x0 + coast_vx * dt_c
            py = coast_y0 + coast_vy * dt_c

            can_reacquire = True
            if coast_reason == "sign" and _under_sign_zone(px, py, sign_box, y_pad=14.0):
                can_reacquire = False

            reacq = None
            if can_reacquire:
                cands: list[tuple[float, dict[str, float]]] = []
                for b in blobs:
                    if b["merged"] > 0.5:
                        continue
                    if coast_reason == "sign" and _under_sign_zone(b["x"], b["y"], sign_box, y_pad=13.0):
                        continue
                    d_pos = math.hypot(b["x"] - px, b["y"] - py)
                    tol = 24.0 if coast_reason == "sign" else 24.0
                    if d_pos > tol:
                        continue
                    # Score joint position + post-split velocity alignment!
                    score = d_pos
                    lv = _lookahead_velocity(frame_blobs, f, b["x"], b["y"], fps, steps=3)
                    if lv is not None and math.hypot(coast_vx, coast_vy) > 20.0:
                        d_vel = math.hypot(lv[0] - coast_vx, lv[1] - coast_vy)
                        # Reject blobs moving in a starkly different direction (e.g. perpendicular crossing partner)
                        if coast_reason == "merge" and d_vel > 75.0:
                            continue
                        score += 0.28 * d_vel
                    cands.append((score, b))
                if cands:
                    cands.sort(key=lambda z: z[0])
                    reacq = cands[0][1]

            if reacq is not None:
                cur_x, cur_y = reacq["x"], reacq["y"]
                coasting = False
                coast_reason = ""
                # Keep clean_hist strictly real observations; start fresh with this clean point + carry velocity
                clean_hist = [(f, cur_x, cur_y)]
                lv = _lookahead_velocity(frame_blobs, f, cur_x, cur_y, fps, steps=2)
                if lv is not None:
                    vx, vy = lv
                else:
                    vx, vy = coast_vx, coast_vy
                traj.append((f, cur_x, cur_y, True))
                continue

            cur_x, cur_y = px, py
            traj.append((f, cur_x, cur_y, False))
            if dt_c > 1.4 and blobs:
                best = min(blobs, key=lambda b: math.hypot(b["x"] - px, b["y"] - py))
                if math.hypot(best["x"] - px, best["y"] - py) < 36.0:
                    cur_x, cur_y = best["x"], best["y"]
                    coasting = False
                    clean_hist = [(f, cur_x, cur_y)]
            continue

        # During reveal window (t < 1.5s) on shelf, opened box sprite is wider — stay locked at shelf spot
        if f < int(1.5 * fps) and cur_x < 85.0:
            near_shelf = [b for b in blobs if math.hypot(b["x"] - cur_x, b["y"] - cur_y) < 20.0]
            if near_shelf:
                b = min(near_shelf, key=lambda bb: math.hypot(bb["x"] - cur_x, bb["y"] - cur_y))
                cur_x, cur_y = b["x"], b["y"]
            clean_hist.append((f, cur_x, cur_y))
            if len(clean_hist) > 10:
                clean_hist.pop(0)
            vx, vy = 0.0, 0.0
            traj.append((f, cur_x, cur_y, True))
            continue

        px = cur_x + vx * dt
        py = cur_y + vy * dt

        # Check 1: Entering the hanging signboard occlusion strip ON Table 1!
        if _under_sign_zone(px, py, sign_box, y_pad=14.0) and abs(vy) > 35.0:
            lvx, lvy = _estimate_velocity(clean_hist, fps, max_span=8)
            if math.hypot(lvx, lvy) > 25.0:
                vx, vy = lvx, lvy
            coasting = True
            coast_reason = "sign"
            coast_f0 = f - 1
            coast_x0 = cur_x
            coast_y0 = cur_y
            coast_vx = vx
            coast_vy = vy
            cur_x = coast_x0 + coast_vx * dt
            cur_y = coast_y0 + coast_vy * dt
            traj.append((f, cur_x, cur_y, False))
            continue

        # Check 2: Find nearby blobs to predicted position (px, py)
        near_iso: list[tuple[float, dict[str, float]]] = []
        near_merged: list[tuple[float, dict[str, float]]] = []
        for b in blobs:
            d_c = math.hypot(b["x"] - px, b["y"] - py)
            in_bb = (b["x0"] - 10.0) <= px <= (b["x1"] + 10.0) and (b["y0"] - 10.0) <= py <= (b["y1"] + 10.0)
            if b["merged"] > 0.5:
                if d_c <= 30.0 or in_bb:
                    near_merged.append((d_c, b))
            else:
                if d_c <= 22.0:
                    near_iso.append((d_c, b))

        # ONLY coast for merge when target actually enters a merged blob (not when blobs are still cleanly separate!)
        if not near_iso and near_merged and math.hypot(vx, vy) > 18.0:
            lvx, lvy = _estimate_velocity(clean_hist, fps, max_span=5)
            if math.hypot(lvx, lvy) > 18.0:
                vx, vy = lvx, lvy
            coasting = True
            coast_reason = "merge"
            coast_f0 = f - 1
            coast_x0 = cur_x
            coast_y0 = cur_y
            coast_vx = vx
            coast_vy = vy
            cur_x = coast_x0 + coast_vx * dt
            cur_y = coast_y0 + coast_vy * dt
            traj.append((f, cur_x, cur_y, False))
            continue

        if near_iso:
            near_iso.sort(key=lambda z: z[0])
            _, best_b = near_iso[0]
            cur_x, cur_y = best_b["x"], best_b["y"]
            clean_hist.append((f, cur_x, cur_y))
            if len(clean_hist) > 10:
                clean_hist.pop(0)
            if len(clean_hist) >= 2:
                vx, vy = _estimate_velocity(clean_hist, fps, max_span=5)
            traj.append((f, cur_x, cur_y, True))
        else:
            cur_x, cur_y = px, py
            traj.append((f, cur_x, cur_y, False))
            if cur_x > w - 12.0 or cur_x < -10.0 or cur_y < -10.0 or cur_y > h + 10.0:
                break

    return traj


# ---------------------------------------------------------------- Surface-Anchored Handoff & Exit Analysis


def _on_any_surface(
    x: float,
    y: float,
    surfaces: list[tuple[float, float, float, float]],
    pad: float = 8.0,
) -> bool:
    return any(
        (r[0] - pad) <= x <= (r[2] + pad) and (r[1] - pad) <= y <= (r[3] + pad)
        for r in surfaces
    )


def _analyze_trajectory(
    traj: list[tuple[int, float, float, bool]],
    fps: float,
    exit_ys: list[float],
    sign_box: tuple[float, float, float, float],
    surfaces: list[tuple[float, float, float, float]],
) -> tuple[str, int, int]:
    """Extract (final_exit_name, num_customer_carriers, last_handoff_sec) from Target Box trajectory."""
    n = len(traj)

    # 1. Identify stationary dwells STRICTLY ON detected static furniture surfaces!
    is_stat = [False] * n
    win = max(5, int(round(0.30 * fps)))  # 6 frames = 0.30s
    i = 0
    while i < n:
        if i + win <= n and _on_any_surface(traj[i][1], traj[i][2], surfaces, pad=8.0):
            xs = [traj[k][1] for k in range(i, i + win)]
            ys = [traj[k][2] for k in range(i, i + win)]
            if (max(xs) - min(xs)) <= 5.5 and (max(ys) - min(ys)) <= 5.5:
                ax = sum(xs) / len(xs)
                ay = sum(ys) / len(ys)
                if _on_any_surface(ax, ay, surfaces, pad=8.0):
                    j = i + win
                    while j < n and math.hypot(traj[j][1] - ax, traj[j][2] - ay) <= 5.0:
                        j += 1
                    for k in range(i, j):
                        is_stat[k] = True
                    i = j
                    continue
        i += 1

    for k in range(1, n - 1):
        if not is_stat[k] and is_stat[k - 1] and is_stat[k + 1]:
            is_stat[k] = True

    dwells: list[tuple[int, int, float, float]] = []
    k = 0
    while k < n:
        if is_stat[k]:
            k0 = k
            while k < n and is_stat[k]:
                k += 1
            if k - k0 >= win:
                ax = sum(traj[m][1] for m in range(k0, k)) / (k - k0)
                ay = sum(traj[m][2] for m in range(k0, k)) / (k - k0)
                dwells.append((k0, k, ax, ay))
        else:
            k += 1

    # 2. Classify each moving leg starting at the end of dwell[d] until dwell[d+1] (or exit)
    customer_legs: list[dict[str, Any]] = []
    for d_idx, (d0, d1, ax, ay) in enumerate(dwells):
        seg_start = d1
        seg_end = dwells[d_idx + 1][0] if (d_idx + 1) < len(dwells) else n
        if seg_end <= seg_start + 2:
            continue

        ex_x = dwells[d_idx + 1][2] if (d_idx + 1) < len(dwells) else traj[seg_end - 1][1]
        ex_y = dwells[d_idx + 1][3] if (d_idx + 1) < len(dwells) else traj[seg_end - 1][2]
        if math.hypot(ex_x - ax, ex_y - ay) < 40.0:
            continue

        # Exclude the Table 1 staff slide crossing beneath the overhead hanging signboard
        sign_hits = sum(
            1
            for m in range(seg_start, seg_end)
            if (sign_box[0] <= traj[m][1] <= sign_box[2]) and (sign_box[1] <= traj[m][2] <= sign_box[3])
        )
        if sign_hits >= 4:
            continue

        # Exact lift-off frame: first frame where box moves >= 4.0px away from resting surface anchor (ax, ay)
        lift_frame = traj[min(n - 1, seg_start)][0]
        for m in range(max(d0, d1 - 3), min(n, seg_end)):
            if math.hypot(traj[m][1] - ax, traj[m][2] - ay) >= 4.0:
                lift_frame = traj[m][0]
                break

        customer_legs.append(
            {
                "lift_frame": lift_frame,
                "lift_sec": int(lift_frame // int(round(fps))),
                "start_pos": (ax, ay),
                "end_pos": (ex_x, ex_y),
            }
        )

    if not customer_legs:
        raise RuntimeError("No customer carrying legs detected in trajectory")

    n_carriers = len(customer_legs)
    last_swap_sec = int(customer_legs[-1]["lift_sec"])

    # 3. Determine final exit from last clean observed frames approaching right wall
    obs = [p for p in traj if p[3]]
    tail = obs[-6:] if len(obs) >= 6 else obs
    if len(tail) >= 2 and tail[-1][1] > tail[0][1] + 5.0:
        x0, y0 = tail[0][1], tail[0][2]
        x1, y1 = tail[-1][1], tail[-1][2]
        slope = (y1 - y0) / (x1 - x0)
        y_exit = y1 + slope * max(0.0, 766.0 - x1)
    else:
        y_exit = traj[-1][2]

    best_exit_idx = min(range(len(exit_ys)), key=lambda idx: abs(exit_ys[idx] - y_exit))
    final_exit = f"{best_exit_idx + 1}号口"
    return final_exit, n_carriers, last_swap_sec


def solve(workdir: Path, seed: int = 0) -> None:
    workdir = Path(workdir)
    vid_path = workdir / VIDEO_NAME
    note_path = workdir / NOTE_NAME

    note_text = note_path.read_text(encoding="utf-8")
    color_cue = _parse_color_cue(note_text)
    w, h, fps = _ffprobe_video(vid_path)

    exit_ys: list[float] = []
    sign_box = (228.0, 225.0, 424.0, 295.0)
    surfaces: list[tuple[float, float, float, float]] = []
    best_reveal = (-1, 52.0, h * 0.5)
    frame_blobs: list[list[dict[str, float]]] = []
    reveal_scan_lo = int(round(0.35 * fps))
    reveal_scan_hi = int(round(1.65 * fps))

    for f_idx, frame in _iter_frames(vid_path, w, h):
        if f_idx == 0:
            exit_ys = _detect_exits(frame)
            sign_box = _detect_sign_box(frame)
            surfaces = _detect_furniture_surfaces(frame, sign_box)
        if reveal_scan_lo <= f_idx <= reveal_scan_hi and (f_idx % 2 == 0):
            sc, rx, ry = _score_reveal_frame(frame, color_cue)
            if sc > best_reveal[0]:
                best_reveal = (sc, rx, ry)
        frame_blobs.append(_detect_kraft_boxes(frame))

    init_x, init_y = best_reveal[1], best_reveal[2]
    traj = _track_target_box(frame_blobs, init_x, init_y, fps, w, h, sign_box)
    final_exit, n_carriers, last_swap_sec = _analyze_trajectory(traj, fps, exit_ys, sign_box, surfaces)
    mmss = f"{last_swap_sec // 60:02d}:{last_swap_sec % 60:02d}"

    out_text = (
        f"最终出口：{final_exit}\n"
        f"经手人数：{n_carriers}\n"
        f"最后换手时间：{mmss}\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out_text, encoding="utf-8")
