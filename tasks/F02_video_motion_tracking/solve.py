"""Independent reference solution for F02 (video_motion_tracking).

Reads ONLY from workdir (监控录像.mp4 + 值班说明.txt). Never imports gen.py.
Uses ffmpeg decoding, background subtraction, connected-component centroids,
globally optimal constant-velocity multi-object tracking (across tunnel,
crossings, and snow glitch), and pure-PIL monospace template OCR.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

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


def _load_mono(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in MONO_FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


class MonoOCR:
    """Pure-PIL template OCR for monospace strings (OSD timestamps and box labels)."""

    def __init__(self, size: int, charset: str) -> None:
        self.font = _load_mono(size)
        self.adv = float(self.font.getlength("M"))
        self.cell_w = max(6, int(round(self.adv)))
        bb = self.font.getbbox("Ag09:")
        self.y_pad = 2
        self.cell_h = max(size + 4, (bb[3] if bb else size) + 4)
        self.templates: dict[str, tuple[bytes, int]] = {}
        for ch in charset:
            im = Image.new("L", (self.cell_w, self.cell_h), 0)
            ImageDraw.Draw(im).text((0, self.y_pad), ch, fill=255, font=self.font)
            raw = im.tobytes()
            mass = sum(1 for v in raw if v > 80)
            self.templates[ch] = (raw, mass)

    def _crop_cell(self, grid: bytes, gw: int, gh: int, x0: int, y0: int) -> bytes:
        cw, ch = self.cell_w, self.cell_h
        if 0 <= x0 and x0 + cw <= gw and 0 <= y0 and y0 + ch <= gh:
            return b"".join(grid[(y0 + r) * gw + x0:(y0 + r) * gw + x0 + cw] for r in range(ch))
        out = bytearray(cw * ch)
        for r in range(ch):
            gy = y0 + r
            if 0 <= gy < gh:
                g_off = gy * gw
                t_off = r * cw
                for c in range(cw):
                    gx = x0 + c
                    if 0 <= gx < gw:
                        out[t_off + c] = grid[g_off + gx]
        return bytes(out)

    def _best_char(self, patch: bytes, chars: list[str]) -> tuple[str, int]:
        pmass = sum(1 for v in patch if v > 80)
        if pmass == 0 and " " in chars:
            return " ", 0
        lo = max(0, int(pmass * 0.45) - 6)
        hi = int(pmass * 1.75) + 12
        cands = [ch for ch in chars if lo <= self.templates[ch][1] <= hi] or chars
        best_c = cands[0]
        best_e = 10**9
        for ch in cands:
            e = sum(abs(x - y) for x, y in zip(patch, self.templates[ch][0]))
            if e < best_e:
                best_e = e
                best_c = ch
        return best_c, best_e

    def read_line(self, fg_img: Image.Image, charset: str | None = None, fixed_len: int | None = None) -> str:
        gw, gh = fg_img.size
        grid = fg_img.tobytes()
        chars = list(charset or self.templates.keys())

        min_x, max_x, min_y, max_y = gw, -1, gh, -1
        for y in range(gh):
            row = grid[y * gw:(y + 1) * gw]
            if max(row) > 70:
                if y < min_y:
                    min_y = y
                max_y = y
                for x, v in enumerate(row):
                    if v > 70:
                        if x < min_x:
                            min_x = x
                        if x > max_x:
                            max_x = x
        if max_x < min_x:
            return ""

        n_cal = fixed_len if fixed_len else max(1, min(4, int((max_x - min_x + self.adv) / self.adv)))
        non_space = [c for c in chars if c != " "]
        best_score = 10**12
        best_xy = (min_x, max(0, min_y - self.y_pad - 2))
        for dy in range(min_y - self.y_pad - 5, min_y - self.y_pad + 3):
            for dx in range(min_x - 3, min_x + 3):
                tot = 0
                for k in range(n_cal):
                    cx = int(round(dx + k * self.adv))
                    patch = self._crop_cell(grid, gw, gh, cx, dy)
                    _, e = self._best_char(patch, non_space if k == 0 else chars)
                    tot += e
                if tot < best_score:
                    best_score = tot
                    best_xy = (dx, dy)

        bx, by = best_xy
        n_slots = fixed_len if fixed_len else (int((max_x - bx + self.adv) / self.adv) + 1)
        out: list[str] = []
        for k in range(n_slots):
            cx = int(round(bx + k * self.adv))
            if cx >= gw:
                break
            patch = self._crop_cell(grid, gw, gh, cx, by)
            c, _ = self._best_char(patch, chars)
            out.append(c)
        return "".join(out).strip()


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


def _iter_frames(path: Path, w: int, h: int, vf: str | None = None):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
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
        proc.stdout.close()
        proc.wait()


def _parse_clock_offset(note_path: Path) -> int:
    """Return delta seconds to ADD to OSD time to obtain real Beijing time."""
    text = note_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"比真实北京时间\s*(快|慢)了?\s*(\d+)\s*分\s*(\d+)\s*秒", text)
    if not m:
        return 0
    sign = -1 if m.group(1) == "快" else 1
    return sign * (int(m.group(2)) * 60 + int(m.group(3)))


def _detect_layout(bg: Image.Image) -> tuple[dict[str, tuple[int, int, int, int]], tuple[int, int]]:
    """Auto-detect A/B/C shelf rectangles and tunnel X-span directly from frame 0."""
    w, h = bg.size
    px = bg.load()

    # Find tunnel dark-slate horizontal span at y=200
    tun_xs = [x for x in range(120, 320) if px[x, 200][0] < 75 and px[x, 200][1] < 85 and px[x, 200][2] < 105]
    tun_span = (min(tun_xs), max(tun_xs)) if tun_xs else (182, 254)

    # Find A (greenish), B (bluish), C (purplish) shelf vertical bands along x=760
    def find_band(pred):
        ys = [y for y in range(40, h - 10) if pred(*px[760, y])]
        if not ys:
            return None
        y0, y1 = min(ys), max(ys)
        ym = (y0 + y1) // 2
        xs = [x for x in range(600, w - 4) if pred(*px[x, ym])]
        return (min(xs), y0, max(xs), y1) if xs else None

    a_box = find_band(lambda r, g, b: g > 235 and g - r > 15 and g - b > 10) or (674, 54, 838, 160)
    b_box = find_band(lambda r, g, b: b > 240 and b - r > 20 and b - g > 10) or (674, 184, 838, 290)
    c_box = find_band(lambda r, g, b: r > 230 and b > 240 and b - g > 14 and r - g > 6) or (674, 314, 838, 420)
    return {"A": a_box, "B": b_box, "C": c_box}, tun_span


def _detect_boxes(
    img_small: Image.Image,
    bg_small: Image.Image,
    scale: int,
    tun_span: tuple[int, int],
) -> list[tuple[float, float, int, int]]:
    """Background subtraction + connected-component blob extraction -> [(cx, cy, bw, bh)]."""
    sw, sh = img_small.size
    diff = ImageChops.difference(img_small, bg_small).convert("L")
    raw = diff.tobytes()

    y_min = max(1, 38 // scale)
    tx0 = (tun_span[0] - 4) // scale
    tx1 = (tun_span[1] + 4) // scale

    # Build binary foreground mask (excluding top OSD bar and tunnel roof)
    mask = bytearray(sw * sh)
    active_pts: list[tuple[int, int]] = []
    for y in range(y_min, sh):
        row_off = y * sw
        row = raw[row_off:row_off + sw]
        if max(row) <= 24:
            continue
        for x, v in enumerate(row):
            if v > 24 and not (tx0 <= x <= tx1):
                mask[row_off + x] = 1
                active_pts.append((x, y))

    visited = bytearray(sw * sh)
    blobs: list[tuple[float, float, int, int]] = []
    for x, y in active_pts:
        idx = y * sw + x
        if visited[idx]:
            continue
        stack = [(x, y)]
        visited[idx] = 1
        cnt = 0
        sx = sy = 0
        min_x = max_x = x
        min_y = max_y = y
        while stack:
            cx, cy = stack.pop()
            cnt += 1
            sx += cx
            sy += cy
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < sw and y_min <= ny < sh:
                    nidx = ny * sw + nx
                    if mask[nidx] and not visited[nidx]:
                        visited[nidx] = 1
                        stack.append((nx, ny))
        bw = (max_x - min_x + 1) * scale
        bh = (max_y - min_y + 1) * scale
        # Keep only unoccluded full boxes (reject partial boxes clipped at edge/tunnel)
        min_cnt = max(18, int(900 / (scale * scale)))
        if cnt >= min_cnt and bw >= 36 and bh >= 24:
            blobs.append(((sx / cnt + 0.5) * scale, (sy / cnt + 0.5) * scale, bw, bh))
    return blobs


class Track:
    def __init__(self, tid: int, x: float, y: float, last_f: int = 0) -> None:
        self.tid = tid
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.last_f = last_f
        self.label = ""
        self.history: list[tuple[int, float, float]] = []

    def update(self, f: int, nx: float, ny: float) -> None:
        self.history.append((f, nx, ny))
        # Estimate smooth recent velocity from ~4 frames back (when unoccluded consecutive frames exist)
        ref = None
        for pf, px, py in reversed(self.history[:-1]):
            dt = f - pf
            if 2 <= dt <= 6:
                ref = (pf, px, py)
                break
        if ref is not None:
            dt = f - ref[0]
            self.vx = (nx - ref[1]) / dt
            self.vy = (ny - ref[2]) / dt
        elif len(self.history) >= 2:
            pf, px, py = self.history[-2]
            dt = max(1, f - pf)
            if dt <= 4:
                self.vx = (nx - px) / dt
                self.vy = (ny - py) / dt
        self.x, self.y, self.last_f = nx, ny, f


def _optimal_match(
    preds: list[tuple[float, float, float]],
    dets: list[tuple[float, float]],
) -> list[tuple[int, int]]:
    """Exact minimum-cost bipartite matching (small N <= 8) with per-track gating distance."""
    nt, nd = len(preds), len(dets)
    if nt == 0 or nd == 0:
        return []
    # Precompute allowed (track_i, det_j, dist)
    cost: list[list[float | None]] = [[None] * nd for _ in range(nt)]
    for i, (px, py, gate) in enumerate(preds):
        for j, (dx, dy) in enumerate(dets):
            d = math.hypot(px - dx, py - dy)
            if d <= gate:
                cost[i][j] = d

    # Maximize number of matched pairs, tie-break by minimum total distance
    best_cnt = -1
    best_sum = 1e18
    best_pairs: list[tuple[int, int]] = []

    def dfs(ti: int, used_mask: int, cur_cnt: int, cur_sum: float, cur_pairs: list[tuple[int, int]]) -> None:
        nonlocal best_cnt, best_sum, best_pairs
        if cur_cnt + (nt - ti) < best_cnt:
            return
        if ti == nt:
            if cur_cnt > best_cnt or (cur_cnt == best_cnt and cur_sum < best_sum):
                best_cnt = cur_cnt
                best_sum = cur_sum
                best_pairs = list(cur_pairs)
            return
        # Try matching ti with each feasible detection j
        for j in range(nd):
            if not (used_mask & (1 << j)) and cost[ti][j] is not None:
                cur_pairs.append((ti, j))
                dfs(ti + 1, used_mask | (1 << j), cur_cnt + 1, cur_sum + cost[ti][j], cur_pairs)
                cur_pairs.pop()
        # Or leave track ti unmatched
        dfs(ti + 1, used_mask, cur_cnt, cur_sum, cur_pairs)

    dfs(0, 0, 0, 0.0, [])
    return best_pairs


def _in_shelf(x: float, y: float, shelves: dict[str, tuple[int, int, int, int]]) -> str | None:
    for name, (x0, y0, x1, y1) in shelves.items():
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return None


def _fmt_hms(total_sec: int) -> str:
    s = total_sec % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_retraction: bool = False,
    ignore_clock_offset: bool = False,
    use_video_elapsed: bool = False,
    swap_crossing: bool = False,
) -> None:
    workdir = Path(workdir)
    video_p = workdir / "监控录像.mp4"
    note_p = workdir / "值班说明.txt"
    offset_delta = _parse_clock_offset(note_p)

    w, h, fps = _ffprobe_video(video_p)
    scale = 6
    sw, sh = w // scale, h // scale

    ocr_osd = MonoOCR(20, "0123456789:- ")
    ocr_box = MonoOCR(22, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")

    bg_small: Image.Image | None = None
    shelves: dict[str, tuple[int, int, int, int]] = {}
    tun_span = (182, 254)
    osd_start_s = 0
    tracks: list[Track] = []
    n_total_frames = 0

    for f, img in _iter_frames(video_p, w, h):
        n_total_frames = f + 1
        img_small = img.resize((sw, sh), Image.NEAREST)

        if f == 0:
            bg_small = img_small
            shelves, tun_span = _detect_layout(img)
            # OCR initial OSD date+clock (YYYY-MM-DD HH:MM:SS) from top-right dark bar
            osd_crop = img.crop((590, 4, 848, 32)).convert("L").point(lambda v: v if v > 150 else 0)
            osd_txt = ocr_osd.read_line(osd_crop, "0123456789:- ", fixed_len=19)
            m = re.search(r"(\d{2}):(\d{2}):(\d{2})", osd_txt)
            if m:
                osd_start_s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            continue

        assert bg_small is not None
        # Detect snow/static glitch frame: sample 16 points along top solid-dark OSD border y=2
        if any(img.getpixel((xx, 2))[0] > 40 for xx in range(20, w - 20, 50)):
            continue

        blobs = _detect_boxes(img_small, bg_small, scale, tun_span)
        dets = [(cx, cy) for cx, cy, _, _ in blobs]

        # Predict active tracks (last seen within 36 frames = 2.4s to bridge tunnel & glitch)
        active = [tr for tr in tracks if (f - tr.last_f) <= 36]
        preds: list[tuple[float, float, float]] = []
        for tr in active:
            dt = f - tr.last_f
            # Use constant-velocity prediction (except if track was stationary)
            px = tr.x + tr.vx * dt
            py = tr.y + tr.vy * dt
            gate = min(120.0, 42.0 + 4.5 * dt)
            preds.append((px, py, gate))

        pairs = _optimal_match(preds, dets)
        matched_dets = set()
        for ti, dj in pairs:
            tr = active[ti]
            dx, dy = dets[dj]
            tr.update(f, dx, dy)
            matched_dets.add(dj)

        # Spawn new tracks for unmatched detections entering from the left scan zone
        for dj, (dx, dy) in enumerate(dets):
            if dj in matched_dets:
                continue
            if dx < tun_span[0] - 10:
                tr = Track(tid=len(tracks), x=dx, y=dy, last_f=f)
                tr.history.append((f, dx, dy))
                tracks.append(tr)

        # OCR any unlabeled track paused cleanly inside the scan zone
        for tr in tracks:
            if tr.label or tr.last_f != f:
                continue
            if 65 <= tr.x <= 125 and len(tr.history) >= 5:
                _, px0, py0 = tr.history[-4]
                if math.hypot(tr.x - px0, tr.y - py0) < 4.0:
                    # Locate exact white sticker interior around (tr.x, tr.y) to avoid border pixels
                    cx_i, cy_i = int(round(tr.x)), int(round(tr.y))
                    rx0, ry0 = max(0, cx_i - 26), max(0, cy_i - 20)
                    rx1, ry1 = min(w, cx_i + 26), min(h, cy_i + 20)
                    patch = img.crop((rx0, ry0, rx1, ry1)).convert("L")
                    pw, ph = patch.size
                    pbytes = patch.tobytes()
                    wxs = [x for y in range(ph) for x in range(pw) if pbytes[y * pw + x] > 235]
                    wys = [y for y in range(ph) for x in range(pw) if pbytes[y * pw + x] > 235]
                    if wxs and wys:
                        sx0 = min(wxs) + 2
                        sx1 = max(wxs) - 1
                        sy0 = min(wys) + 2
                        sy1 = max(wys) - 1
                        if sx1 - sx0 >= 22 and sy1 - sy0 >= 14:
                            inner = patch.crop((sx0, sy0, sx1, sy1))
                            fg = inner.point(lambda v: max(0, 255 - v) if v < 190 else 0)
                            code = ocr_box.read_line(fg, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", fixed_len=2)
                            if re.fullmatch(r"[A-Z]\d", code):
                                tr.label = code

    # Simulate naive sparse/crossing swap error for wrong/swap_crossing_ids.py:
    # swaps the labels of the first two boxes that cross paths in the sorting bay (tracks[0] and tracks[1])
    if swap_crossing and len(tracks) >= 2:
        tracks[0].label, tracks[1].label = tracks[1].label, tracks[0].label

    # Analyze each track's shelf occupancy over time
    a_final: list[str] = []
    b_final: list[str] = []
    retract_id = ""
    leave_frame = 0

    for tr in tracks:
        if not tr.label:
            continue
        # Shelf sequence per recorded frame
        shelf_seq = [(fr, _in_shelf(x, y, shelves)) for fr, x, y in tr.history]
        # Find first sustained dwell (>= 15 frames = 1.0s) in any shelf
        first_dwell_shelf = None
        first_dwell_end_idx = -1
        run_shelf = None
        run_len = 0
        for idx_s, (fr, sh_name) in enumerate(shelf_seq):
            if sh_name is not None and sh_name == run_shelf:
                run_len += 1
            elif sh_name is not None:
                run_shelf = sh_name
                run_len = 1
            else:
                run_shelf = None
                run_len = 0
            if run_len == 15 and first_dwell_shelf is None:
                first_dwell_shelf = run_shelf
                first_dwell_end_idx = idx_s

        if ignore_retraction:
            # Naive approach: assumes the FIRST shelf a box settles in is its permanent final shelf!
            if first_dwell_shelf == "A":
                a_final.append(tr.label)
            elif first_dwell_shelf == "B":
                b_final.append(tr.label)
            continue

        # Check final position at end of video (track still present near end of video)
        last_fr, last_sh = shelf_seq[-1]
        if last_fr >= n_total_frames - 10:
            if last_sh == "A":
                a_final.append(tr.label)
            elif last_sh == "B":
                b_final.append(tr.label)

        # Check if track later exited its first sustained shelf
        if first_dwell_shelf is not None:
            after = shelf_seq[first_dwell_end_idx + 1:]
            left_frames = [fr for fr, sh_name in after if sh_name != first_dwell_shelf]
            if len(left_frames) >= 5:
                retract_id = tr.label
                leave_frame = left_frames[0]

    a_final.sort()
    b_final.sort()

    elapsed_leave_s = int(round(leave_frame / fps))
    osd_leave_s = osd_start_s + elapsed_leave_s
    beijing_leave_s = osd_leave_s + offset_delta

    if ignore_retraction:
        retract_id = "无"
        out_time = "00:00:00"
    elif use_video_elapsed:
        out_time = _fmt_hms(elapsed_leave_s)
    elif ignore_clock_offset:
        out_time = _fmt_hms(osd_leave_s)
    else:
        out_time = _fmt_hms(beijing_leave_s)

    a_str = ", ".join(a_final) if a_final else "无"
    b_str = ", ".join(b_final) if b_final else "无"
    out_text = (
        f"A区最终包裹：{a_str}\n"
        f"B区最终包裹：{b_str}\n"
        f"二次搬走包裹：{retract_id}\n"
        f"首次离开原货架时间：{out_time}\n"
    )
    (workdir / "分拣核对.txt").write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
