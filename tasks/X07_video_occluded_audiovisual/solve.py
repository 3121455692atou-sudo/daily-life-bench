"""Independent reference solution for X07 (video_occluded_audiovisual).

Reads ONLY from workdir (分拣监控.mp4 + 分拣台操作规范.txt). Never imports gen.py.
Pipeline:
  1. Decode 854x480 RGB24 video and 16kHz mono PCM audio via ffmpeg.
  2. Auto-detect rigid steel overpass landmark, register camera jitter (+/-3px)
     per frame via normalized SAD, and normalize per-frame fluorescent brightness.
  3. Auto-detect bridge span, crossover arrows (1->2 / 2->1), flipper hood,
     photoelectric laser X, and A/B shelf bounds from stabilized frame 0.
  4. Exclude top/bottom pedestrian patrol walkways, subtract stabilized background
     using max-channel RGB difference (robust over textured warm-brown floor stains),
     and track cartons before and after the opaque overpass bridge.
  5. Isolate the central tilted white sticker via connected components, deskew via
     minimum-area bounding box angle search, and OCR 2-char IDs via C-fast PIL templates.
  6. Match pre-bridge tracks to post-bridge tracks globally using visually verified
     bridge crossover direction + pre/post horizontal velocity & transit-time prediction.
  7. Align each carton's exact laser-gate crossing timestamp with the 16kHz audio
     track using Goertzel DFT to distinguish PASS (high double-beep), REJECT
     (low sustained buzz), and MISS (ambient noise only).
  8. Determine final shelf residence at end of video (handling late retractions)
     and write 分拣验收.txt.
"""
from __future__ import annotations

import array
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
    """C-accelerated pure-PIL template OCR for 2-char monospace labels."""

    def __init__(self, size: int, charset: str) -> None:
        self.font = _load_mono(size)
        self.adv = float(self.font.getlength("M"))
        self.cell_w = max(6, int(round(self.adv)))
        bb = self.font.getbbox("Ag09")
        self.y_pad = 2
        self.cell_h = max(size + 4, (bb[3] if bb else size) + 4)
        self.templates: dict[str, tuple[Image.Image, int]] = {}
        for ch in charset:
            im = Image.new("L", (self.cell_w, self.cell_h), 0)
            ImageDraw.Draw(im).text((0, self.y_pad), ch, fill=255, font=self.font)
            hist = im.histogram()
            mass = sum(hist[81:])
            self.templates[ch] = (im, mass)

    def _best_char(self, patch_img: Image.Image, chars: list[str]) -> tuple[str, int]:
        pmass = sum(patch_img.histogram()[81:])
        lo = max(0, int(pmass * 0.45) - 10)
        hi = int(pmass * 1.85) + 16
        cands = [ch for ch in chars if lo <= self.templates[ch][1] <= hi] or chars
        best_c = cands[0]
        best_e = 10**9
        for ch in cands:
            e = _hist_sum(ImageChops.difference(patch_img, self.templates[ch][0]))
            if e < best_e:
                best_e = e
                best_c = ch
        return best_c, best_e

    def read_code2(self, fg_img: Image.Image) -> tuple[str, int]:
        """Match a 2-char [A-Z][0-9] code on a white-on-black foreground crop."""
        bb = fg_img.point(lambda v: 255 if v > 70 else 0).getbbox()
        if bb is None:
            return "", 10**12
        min_x, min_y = bb[0], bb[1]
        cw, ch = self.cell_w, self.cell_h
        adv_i = int(round(self.adv))

        # Pad fg_img slightly so crop always stays cleanly in-bounds
        pad = 6
        padded = Image.new("L", (fg_img.width + 2 * pad, fg_img.height + 2 * pad), 0)
        padded.paste(fg_img, (pad, pad))

        letters = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        digits = list("0123456789")
        best_score = 10**12
        best_code = ""
        # Estimate expected glyph top inside template cell
        t_bb = self.font.getbbox("R2")
        t_top = (t_bb[1] if t_bb else 2) + self.y_pad
        base_dy = min_y - t_top

        for dy in range(base_dy - 2, base_dy + 3):
            for dx in range(min_x - 2, min_x + 3):
                p0 = padded.crop((dx + pad, dy + pad, dx + pad + cw, dy + pad + ch))
                c0, e0 = self._best_char(p0, letters)
                if e0 >= best_score:
                    continue
                x1 = dx + adv_i + pad
                p1 = padded.crop((x1, dy + pad, x1 + cw, dy + pad + ch))
                c1, e1 = self._best_char(p1, digits)
                tot = e0 + e1
                if tot < best_score:
                    best_score = tot
                    best_code = c0 + c1
        return best_code, best_score


def _ffprobe_media(path: Path) -> tuple[int, int, float, int]:
    p = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(path)],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(p.stdout)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    astreams = [s for s in info["streams"] if s.get("codec_type") == "audio"]
    sr = int(astreams[0]["sample_rate"]) if astreams else 16000
    return w, h, fps, sr


def _decode_audio_pcm(path: Path, sr: int) -> array.array:
    p = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
            "-f", "s16le", "-",
        ],
        capture_output=True, check=True,
    )
    samples = array.array("h")
    samples.frombytes(p.stdout)
    return samples


def _iter_video_frames(path: Path, w: int, h: int, stride: int = 2):
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-an",
    ]
    if stride > 1:
        cmd += ["-vf", "select=not(mod(n\\," + str(stride) + "))", "-vsync", "0"]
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
            yield idx * stride, Image.frombytes("RGB", (w, h), buf)
            idx += 1
    finally:
        proc.stdout.close()
        proc.wait()


def _detect_layout(f0: Image.Image) -> dict:
    """Auto-detect bridge, flipper hood, crossover direction, laser X, and A/B shelves from frame 0."""
    w, h = f0.size
    px = f0.load()

    def is_steel(rgb: tuple[int, int, int]) -> bool:
        r, g, b = rgb
        return r < 80 and g < 88 and b < 102 and b >= r - 6

    br_xs = [x for x in range(280, 520) if sum(is_steel(px[x, y]) for y in range(110, 370, 10)) >= 14]
    bx0, bx1 = (min(br_xs), max(br_xs)) if br_xs else (346, 468)
    bmid = (bx0 + bx1) // 2
    br_ys = [
        y for y in range(40, h - 20)
        if is_steel(px[bmid, y]) or (px[bmid, y][0] > 180 and px[bmid, y][1] > 140 and px[bmid, y][2] < 80)
    ]
    by0, by1 = (min(br_ys), max(br_ys)) if br_ys else (72, 408)

    fl_xs = [x for x in range(110, 260) if sum(is_steel(px[x, y]) for y in range(110, 370, 10)) >= 16]
    fx0, fx1 = (min(fl_xs), max(fl_xs)) if fl_xs else (152, 214)

    def find_shelf(pred):
        ys = [y for y in range(60, h - 30) if pred(*px[760, y])]
        if not ys:
            return None
        y0, y1 = min(ys), max(ys)
        ym = (y0 + y1) // 2
        xs = [x for x in range(620, w - 4) if pred(*px[x, ym])]
        return (min(xs), y0, max(xs), y1) if xs else None

    a_box = find_shelf(lambda r, g, b: g > 170 and g - r > 18 and g - b > 12) or (688, 82, 838, 216)
    b_box = find_shelf(lambda r, g, b: b > 185 and b - r > 22 and b - g > 12) or (688, 262, 838, 396)

    best_lx = bx1 + 80
    best_red = -1e9
    for x in range(bx1 + 25, a_box[0] - 40):
        score = sum(px[x, y][0] - max(px[x, y][1], px[x, y][2]) for y in range(110, 370, 4))
        if score > best_red:
            best_red = score
            best_lx = x

    probe_x = max(fx1 + 15, bx0 - 50)
    belt_ys = [
        y for y in range(by0 + 20, by1 - 20)
        if 55 <= px[probe_x, y][0] <= 125 and px[probe_x, y][2] > px[probe_x, y][0] + 6
    ]
    mid_y = (by0 + by1) // 2
    l1_ys = [y for y in belt_ys if y < mid_y]
    l2_ys = [y for y in belt_ys if y > mid_y]
    lane1_y = int(round(sum(l1_ys) / len(l1_ys))) if l1_ys else 152
    lane2_y = int(round(sum(l2_ys) / len(l2_ys))) if l2_ys else 328

    def bright_arrow_hits(x0: int, y0: int, x1: int, y1: int) -> int:
        hits = 0
        for step in range(1, 20):
            u = step / 20.0
            sx = int(round(x0 + (x1 - x0) * u))
            sy = int(round(y0 + (y1 - y0) * u))
            r, g, b = px[sx, sy]
            if max(r, g, b) > 175 and (abs(r - b) > 45 or abs(g - r) > 45):
                hits += 1
        return hits

    diag_hits = (
        bright_arrow_hits(bx0 + 18, lane1_y, bx1 - 18, lane2_y)
        + bright_arrow_hits(bx0 + 18, lane2_y, bx1 - 18, lane1_y)
    )
    straight_hits = (
        bright_arrow_hits(bx0 + 18, lane1_y, bx1 - 18, lane1_y)
        + bright_arrow_hits(bx0 + 18, lane2_y, bx1 - 18, lane2_y)
    )

    return {
        "bridge": (bx0, by0, bx1, by1),
        "flipper": (fx0, fx1),
        "shelves": {"A": a_box, "B": b_box},
        "laser_x": best_lx,
        "lane_y": {1: lane1_y, 2: lane2_y},
        "mid_y": mid_y,
        "is_crossover": diag_hits > straight_hits,
    }


def _hist_sum(img: Image.Image) -> int:
    return sum(i * c for i, c in enumerate(img.histogram()) if c)


def _patch_mean(gray: Image.Image) -> float:
    h = gray.histogram()
    tot = sum(h)
    return sum(i * c for i, c in enumerate(h) if c) / max(1, tot)


def _register_frame_fast(
    cur_img: Image.Image,
    ref_patch: Image.Image,
    ref_mean: float,
    anchor_box: tuple[int, int, int, int],
    prev_shift: tuple[int, int],
) -> tuple[int, int, float]:
    """Fast integer camera jitter & brightness estimator on a small cropped bridge ROI."""
    ax0, ay0, ax1, ay1 = anchor_box
    w, h = cur_img.size
    aw, ah = ax1 - ax0, ay1 - ay0
    margin = 8
    rx0 = max(0, ax0 - margin)
    ry0 = max(0, ay0 - margin)
    rx1 = min(w, ax1 + margin)
    ry1 = min(h, ay1 + margin)
    roi = cur_img.crop((rx0, ry0, rx1, ry1)).convert("L")
    ox = ax0 - rx0
    oy = ay0 - ry0

    def eval_shift(dx: int, dy: int) -> tuple[float, float]:
        cx0, cy0 = ox - dx, oy - dy
        if cx0 < 0 or cy0 < 0 or cx0 + aw > roi.width or cy0 + ah > roi.height:
            return 1e18, 1.0
        patch = roi.crop((cx0, cy0, cx0 + aw, cy0 + ah))
        m = _patch_mean(patch)
        gain = ref_mean / max(10.0, m)
        lut = [min(255, int(round(i * gain))) for i in range(256)]
        sad = float(_hist_sum(ImageChops.difference(ref_patch, patch.point(lut))))
        return sad, gain

    pdx, pdy = prev_shift
    best_err = 1e18
    best = (pdx, pdy, 1.0)
    for dy in range(max(-7, pdy - 1), min(8, pdy + 2)):
        for dx in range(max(-7, pdx - 1), min(8, pdx + 2)):
            err, gain = eval_shift(dx, dy)
            if err < best_err:
                best_err = err
                best = (dx, dy, gain)

    if best_err > aw * ah * 7.0:
        for dy in range(max(-7, pdy - 3), min(8, pdy + 4)):
            for dx in range(max(-7, pdx - 3), min(8, pdx + 4)):
                err, gain = eval_shift(dx, dy)
                if err < best_err:
                    best_err = err
                    best = (dx, dy, gain)

    if best_err > aw * ah * 11.0:
        for dy in range(-7, 8):
            for dx in range(-7, 8):
                err, gain = eval_shift(dx, dy)
                if err < best_err:
                    best_err = err
                    best = (dx, dy, gain)
    return best


def _stabilize_small(img: Image.Image, dx: int, dy: int, gain: float, sw: int, sh: int) -> Image.Image:
    """Shift + downsample to (sw, sh) + brightness-normalize fast."""
    w, h = img.size
    if dx != 0 or dy != 0:
        small = img.transform(
            (sw, sh),
            Image.Transform.AFFINE,
            (w / sw, 0.0, -dx, 0.0, h / sh, -dy),
            resample=Image.Resampling.NEAREST,
        )
    else:
        small = img.resize((sw, sh), Image.Resampling.NEAREST)
    if abs(gain - 1.0) > 0.004:
        lut = [min(255, max(0, int(round(i * gain)))) for i in range(256)] * 3
        small = small.point(lut)
    return small


def _detect_boxes(
    img_small: Image.Image,
    bg_small: Image.Image,
    scale: int,
    layout: dict,
) -> list[tuple[float, float, int, int]]:
    """Max-channel RGB background subtraction + corridor/shape filtering."""
    sw, sh = img_small.size
    dr, dg, db = ImageChops.difference(img_small, bg_small).split()
    max_diff = ImageChops.lighter(ImageChops.lighter(dr, dg), db)
    raw = max_diff.tobytes()

    bx0, by0, bx1, by1 = layout["bridge"]
    fx0, fx1 = layout["flipper"]
    lx = layout["laser_x"]

    y_top = max(2, (by0 + 2) // scale)
    y_bot = min(sh - 2, (by1 - 2) // scale)
    x_chute_min = (lx + 12) // scale

    fx0_s, fx1_s = (fx0 - 3) // scale, (fx1 + 3) // scale
    bx0_s, bx1_s = (bx0 - 3) // scale, (bx1 + 3) // scale
    lx_s = lx // scale

    thresh = 20
    mask = bytearray(sw * sh)
    active_pts: list[tuple[int, int]] = []
    for y in range(y_top, sh - 2):
        row_off = y * sw
        row = raw[row_off:row_off + sw]
        if max(row) <= thresh:
            continue
        in_bottom = y > y_bot
        for x in range(2, sw - 2):
            if in_bottom and x < x_chute_min:
                continue
            if fx0_s <= x <= fx1_s or bx0_s <= x <= bx1_s:
                continue
            if abs(x - lx_s) <= 1 and row[x] < 70:
                continue
            if row[x] > thresh:
                mask[row_off + x] = 1
                active_pts.append((x, y))

    visited = bytearray(sw * sh)
    blobs: list[tuple[float, float, int, int]] = []
    min_cnt = max(9, int(760 / (scale * scale)))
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
                if 2 <= nx < sw - 2 and y_top <= ny < sh - 2:
                    nidx = ny * sw + nx
                    if mask[nidx] and not visited[nidx]:
                        visited[nidx] = 1
                        stack.append((nx, ny))
        bw = (max_x - min_x + 1) * scale
        bh = (max_y - min_y + 1) * scale
        fill = cnt / max(1, (max_x - min_x + 1) * (max_y - min_y + 1))
        if cnt >= min_cnt and 30 <= bw <= 72 and 20 <= bh <= 58 and fill >= 0.50:
            blobs.append(((sx / cnt + 0.5) * scale, (sy / cnt + 0.5) * scale, bw, bh))
    return blobs


class Track:
    def __init__(self, tid: int, x: float, y: float, f: int) -> None:
        self.tid = tid
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.last_f = f
        self.label = ""
        self.label_votes: dict[str, int] = {}
        self.history: list[tuple[int, float, float]] = [(f, x, y)]

    def update(self, f: int, nx: float, ny: float) -> None:
        self.history.append((f, nx, ny))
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
    nt, nd = len(preds), len(dets)
    if nt == 0 or nd == 0:
        return []
    cost: list[list[float | None]] = [[None] * nd for _ in range(nt)]
    for i, (px, py, gate) in enumerate(preds):
        for j, (dx, dy) in enumerate(dets):
            d = math.hypot(px - dx, py - dy)
            if d <= gate:
                cost[i][j] = d

    best_cnt = -1
    best_sum = 1e18
    best_pairs: list[tuple[int, int]] = []

    def dfs(ti: int, used: int, cnt: int, total: float, pairs: list[tuple[int, int]]) -> None:
        nonlocal best_cnt, best_sum, best_pairs
        if cnt + (nt - ti) < best_cnt:
            return
        if ti == nt:
            if cnt > best_cnt or (cnt == best_cnt and total < best_sum):
                best_cnt = cnt
                best_sum = total
                best_pairs = list(pairs)
            return
        for j in range(nd):
            if not (used & (1 << j)) and cost[ti][j] is not None:
                pairs.append((ti, j))
                dfs(ti + 1, used | (1 << j), cnt + 1, total + cost[ti][j], pairs)
                pairs.pop()
        dfs(ti + 1, used, cnt, total, pairs)

    dfs(0, 0, 0, 0.0, [])
    return best_pairs


def _isolate_central_sticker(gray_crop: Image.Image) -> Image.Image | None:
    """Keep ONLY the largest central bright-white connected component (excludes turntable ring!)."""
    cw, ch = gray_crop.size
    raw = gray_crop.tobytes()
    visited = bytearray(cw * ch)
    cx0, cy0 = cw / 2.0, ch / 2.0
    best_comp: list[tuple[int, int]] = []
    best_score = -1.0

    for y in range(ch):
        off = y * cw
        for x in range(cw):
            idx = off + x
            if raw[idx] > 215 and not visited[idx]:
                stack = [(x, y)]
                visited[idx] = 1
                comp: list[tuple[int, int]] = []
                sx = sy = 0
                while stack:
                    px, py = stack.pop()
                    comp.append((px, py))
                    sx += px
                    sy += py
                    for nx, ny in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1)):
                        if 0 <= nx < cw and 0 <= ny < ch:
                            nidx = ny * cw + nx
                            if raw[nidx] > 215 and not visited[nidx]:
                                visited[nidx] = 1
                                stack.append((nx, ny))
                if len(comp) >= 180:
                    mx, my = sx / len(comp), sy / len(comp)
                    dist = math.hypot(mx - cx0, my - cy0)
                    score = len(comp) - dist * 18.0
                    if score > best_score:
                        best_score = score
                        best_comp = comp

    if not best_comp:
        return None
    mask = bytearray(cw * ch)
    for x, y in best_comp:
        mask[y * cw + x] = 255
    return Image.frombytes("L", (cw, ch), bytes(mask))


def _ocr_tilted_box(gray_crop: Image.Image, ocr: MonoOCR) -> str:
    """Isolate central white sticker, deskew via min-area bounding box, and OCR 2-char ID."""
    w_mask = _isolate_central_sticker(gray_crop)
    if w_mask is None:
        return ""

    # Center both gray_crop and w_mask around the sticker's bbox center on a padded canvas
    sbb = w_mask.getbbox()
    assert sbb is not None
    scx = (sbb[0] + sbb[2]) // 2
    scy = (sbb[1] + sbb[3]) // 2
    can_w, can_h = 60, 48
    ox, oy = can_w // 2 - scx, can_h // 2 - scy
    can_g = Image.new("L", (can_w, can_h), 120)
    can_g.paste(gray_crop, (ox, oy))
    can_m = Image.new("L", (can_w, can_h), 0)
    can_m.paste(w_mask, (ox, oy))

    # Find exact deskew angle by minimum axis-aligned bounding-box area of white sticker mask
    scored_angles: list[tuple[int, int]] = []
    for ang in (-10, -8, -7, -6, -4, 0, 4, 6, 7, 8, 10):
        rm = can_m.rotate(-ang, resample=Image.Resampling.NEAREST, fillcolor=0)
        bb = rm.getbbox()
        if bb is None:
            continue
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        scored_angles.append((area, ang))
    if not scored_angles:
        return ""
    scored_angles.sort()

    best_code = ""
    best_err = 10**12
    for _, ang in scored_angles[:1]:
        rot_g = can_g.rotate(-ang, resample=Image.Resampling.BICUBIC, fillcolor=120)
        rot_m = can_m.rotate(-ang, resample=Image.Resampling.NEAREST, fillcolor=0)
        bb = rot_m.getbbox()
        if bb is None:
            continue
        sx0, sy0, sx1, sy1 = bb[0] + 1, bb[1] + 1, bb[2] - 1, bb[3] - 1
        if sx1 - sx0 < 20 or sy1 - sy0 < 14:
            continue
        inner = rot_g.crop((sx0, sy0, sx1, sy1))
        fg = inner.point(lambda v: max(0, 255 - v) if v < 175 else 0)
        code, err = ocr.read_code2(fg)
        if re.fullmatch(r"[A-Z]\d", code) and err < best_err:
            best_err = err
            best_code = code
    return best_code


def _fit_line_x(pts: list[tuple[float, float]]) -> tuple[float, float]:
    n = len(pts)
    if n < 2:
        return 100.0, pts[0][1] if pts else 0.0
    mt = sum(t for t, _ in pts) / n
    mx = sum(x for _, x in pts) / n
    num = sum((t - mt) * (x - mx) for t, x in pts)
    den = sum((t - mt) ** 2 for t, _ in pts)
    v = num / den if den > 1e-6 else 100.0
    a = mx - v * mt
    return v, a


def _goertzel_amp(samples: array.array, i0: int, n: int, sr: int, freq: float) -> float:
    k = int(round(n * freq / sr))
    w = 2.0 * math.pi * k / n
    coeff = 2.0 * math.cos(w)
    s0 = s1 = s2 = 0.0
    for idx in range(i0, i0 + n):
        s0 = samples[idx] + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return math.sqrt(max(0.0, power)) / max(1, n)


def _classify_gate_audio(samples: array.array, sr: int, t_gate: float) -> str:
    """Classify PASS (high crisp double-beep), REJECT (low sustained buzz), or MISS (ambient only)."""
    win_n = int(0.04 * sr)
    step_n = int(0.02 * sr)
    n_tot = len(samples)
    start_i = max(0, int(round((t_gate - 0.02) * sr)))
    end_i = min(n_tot - win_n, int(round((t_gate + 0.48) * sr)))

    hi_peak = 0.0
    lo_strong_frames = 0
    lo_peak = 0.0
    base_vals: list[float] = []

    for i0 in range(start_i, max(start_i + 1, end_i), step_n):
        if i0 + win_n > n_tot:
            break
        a_hi = _goertzel_amp(samples, i0, win_n, sr, 1850.0)
        a_lo = _goertzel_amp(samples, i0, win_n, sr, 260.0)
        a_base = _goertzel_amp(samples, i0, win_n, sr, 950.0)
        base_vals.append(a_base)
        if a_hi > hi_peak:
            hi_peak = a_hi
        if a_lo > lo_peak:
            lo_peak = a_lo
        if a_lo > 1200.0:
            lo_strong_frames += 1

    noise_floor = max(40.0, sum(base_vals) / max(1, len(base_vals)))
    if hi_peak > max(1500.0, 12.0 * noise_floor):
        return "PASS"
    if lo_strong_frames >= 8 and lo_peak > max(1400.0, 10.0 * noise_floor):
        return "REJECT"
    return "MISS"


def _in_shelf(x: float, y: float, shelves: dict[str, tuple[int, int, int, int]]) -> str | None:
    for name, (x0, y0, x1, y1) in shelves.items():
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return None


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    ignore_audio: bool = False,
    naive_fifo_bridge: bool = False,
    ignore_retraction: bool = False,
    sparse_miss_id: bool = False,
) -> None:
    workdir = Path(workdir)
    video_p = workdir / "分拣监控.mp4"
    w, h, fps, sr = _ffprobe_media(video_p)
    audio_samples = _decode_audio_pcm(video_p, sr)

    scale = 6
    sw, sh = w // scale, h // scale
    ocr_box = MonoOCR(20, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")

    layout: dict = {}
    anchor_box = (0, 0, 1, 1)
    ref_patch: Image.Image | None = None
    ref_mean = 100.0
    prev_shift = (0, 0)
    bg_small: Image.Image | None = None

    pre_tracks: list[Track] = []
    post_tracks: list[Track] = []
    n_total_frames = 0

    for f, img in _iter_video_frames(video_p, w, h):
        n_total_frames = f + 1

        if f == 0:
            layout = _detect_layout(img)
            bx0, by0, bx1, by1 = layout["bridge"]
            anchor_box = (bx0 + 4, max(8, by0 - 2), min(w - 8, bx0 + 40), min(h - 8, by0 + 18))
            ref_patch = img.crop(anchor_box).convert("L")
            ref_mean = _patch_mean(ref_patch)
            bg_small = img.resize((sw, sh), Image.Resampling.NEAREST)
            continue

        assert ref_patch is not None and bg_small is not None
        dx, dy, gain = _register_frame_fast(img, ref_patch, ref_mean, anchor_box, prev_shift)
        prev_shift = (dx, dy)

        img_small = _stabilize_small(img, dx, dy, gain, sw, sh)
        blobs = _detect_boxes(img_small, bg_small, scale, layout)

        bx0, _, bx1, _ = layout["bridge"]
        fx0, fx1 = layout["flipper"]

        pre_dets = [(cx, cy) for cx, cy, _, _ in blobs if cx < bx0 - 4]
        post_dets = [(cx, cy) for cx, cy, _, _ in blobs if cx > bx1 + 4]

        # --- Update PRE-BRIDGE tracks ---
        active_pre = [tr for tr in pre_tracks if (f - tr.last_f) <= 24]
        preds_pre = []
        for tr in active_pre:
            dt = f - tr.last_f
            vx_eff = tr.vx if abs(tr.vx) > 1.0 else (7.5 if tr.x < fx0 else 6.0)
            px = tr.x + vx_eff * dt
            py = tr.y
            gate = min(95.0, 38.0 + 4.0 * dt)
            preds_pre.append((px, py, gate))

        m_pre = _optimal_match(preds_pre, pre_dets)
        used_pre = set()
        for ti, dj in m_pre:
            tr = active_pre[ti]
            tr.update(f, pre_dets[dj][0], pre_dets[dj][1])
            used_pre.add(dj)

        for dj, (dx_p, dy_p) in enumerate(pre_dets):
            if dj not in used_pre and dx_p < fx0 - 10:
                if all(math.hypot(dx_p - t.x, dy_p - t.y) > 40.0 or (f - t.last_f) > 12 for t in pre_tracks):
                    pre_tracks.append(Track(len(pre_tracks), dx_p, dy_p, f))

        # Deskewed OCR while cleanly paused on turntable (dwell >= 5 sampled frames = ~0.65s)
        for tr in pre_tracks:
            if tr.last_f != f or tr.x > fx0 - 20:
                continue
            if len(tr.history) >= 5 and not tr.label_votes:
                _, px0, py0 = tr.history[-3]
                if math.hypot(tr.x - px0, tr.y - py0) < 3.5:
                    rcx = int(round(tr.x - dx))
                    rcy = int(round(tr.y - dy))
                    rx0, ry0 = max(0, rcx - 26), max(0, rcy - 20)
                    rx1, ry1 = min(w, rcx + 26), min(h, rcy + 20)
                    patch_g = img.crop((rx0, ry0, rx1, ry1)).convert("L")
                    if abs(gain - 1.0) > 0.004:
                        lut = [min(255, max(0, int(round(i * gain)))) for i in range(256)]
                        patch_g = patch_g.point(lut)
                    code = _ocr_tilted_box(patch_g, ocr_box)
                    if code:
                        tr.label_votes[code] = tr.label_votes.get(code, 0) + 1

        # --- Update POST-BRIDGE tracks (turn-safe damping across diverter) ---
        active_post = [tr for tr in post_tracks if (f - tr.last_f) <= 20]
        preds_post = []
        for tr in active_post:
            dt = f - tr.last_f
            damp = 1.0 if dt <= 2 else 0.6
            px = tr.x + tr.vx * dt * damp
            py = tr.y + tr.vy * dt * damp
            gate = min(105.0, 48.0 + 6.0 * dt)
            preds_post.append((px, py, gate))

        m_post = _optimal_match(preds_post, post_dets)
        used_post = set()
        for ti, dj in m_post:
            tr = active_post[ti]
            tr.update(f, post_dets[dj][0], post_dets[dj][1])
            used_post.add(dj)

        for dj, (dx_p, dy_p) in enumerate(post_dets):
            if dj not in used_post and dx_p < layout["laser_x"] - 10:
                if all(math.hypot(dx_p - t.x, dy_p - t.y) > 40.0 or (f - t.last_f) > 10 for t in post_tracks):
                    post_tracks.append(Track(len(post_tracks), dx_p, dy_p, f))

    valid_pre: list[Track] = []
    for tr in pre_tracks:
        if tr.label_votes:
            tr.label = max(tr.label_votes.items(), key=lambda kv: kv[1])[0]
            valid_pre.append(tr)

    bx0, _, bx1, _ = layout["bridge"]
    fx0, fx1 = layout["flipper"]
    lx = layout["laser_x"]
    mid_y = layout["mid_y"]
    bridge_w = float(bx1 - bx0)

    pre_kin: list[tuple[Track, int, float, float]] = []
    for tr in valid_pre:
        seg = [(fr / fps, x) for fr, x, _ in tr.history if fx1 + 14 <= x <= bx0 - 16]
        ys = [y for _, x, y in tr.history if fx1 + 14 <= x <= bx0 - 16]
        if len(seg) < 2:
            seg = [(fr / fps, x) for fr, x, _ in tr.history if x > fx1]
            ys = [y for _, x, y in tr.history if x > fx1]
        vx, a = _fit_line_x(seg)
        t_in = (bx0 - a) / max(15.0, vx)
        lane_in = 1 if (sum(ys) / max(1, len(ys))) < mid_y else 2
        pre_kin.append((tr, lane_in, vx, t_in))

    post_kin: list[tuple[Track, int, float, float, float]] = []
    for tr in post_tracks:
        seg = [(fr / fps, x) for fr, x, _ in tr.history if bx1 + 14 <= x <= lx + 12]
        ys = [y for _, x, y in tr.history if bx1 + 14 <= x <= lx + 12]
        if len(seg) < 2:
            continue
        vx, a = _fit_line_x(seg)
        t_out = (bx1 - a) / max(15.0, vx)
        t_gate = (lx - a) / max(15.0, vx)
        lane_out = 1 if (sum(ys) / max(1, len(ys))) < mid_y else 2
        post_kin.append((tr, lane_out, vx, t_out, t_gate))

    n_match = min(len(pre_kin), len(post_kin))
    matched_pairs: list[tuple[Track, Track, float]] = []

    if naive_fifo_bridge:
        pre_sorted = sorted(pre_kin, key=lambda item: item[3])
        post_sorted = sorted(post_kin, key=lambda item: item[3])
        for i in range(n_match):
            matched_pairs.append((pre_sorted[i][0], post_sorted[i][0], post_sorted[i][4]))
    else:
        is_cross = layout["is_crossover"]
        best_cost = 1e18
        best_perm = tuple(range(n_match))
        for perm in itertools.permutations(range(len(post_kin)), n_match):
            tot = 0.0
            for i, j in enumerate(perm):
                _, l_in, vx_in, t_in = pre_kin[i]
                _, l_out, vx_out, t_out, _ = post_kin[j]
                exp_lane = (3 - l_in) if is_cross else l_in
                if l_out != exp_lane:
                    tot += 1e6
                t_pred = t_in + bridge_w / max(20.0, vx_in)
                tot += abs(t_pred - t_out) * 120.0 + abs(vx_in - vx_out) * 0.6
                if tot >= best_cost:
                    break
            if tot < best_cost:
                best_cost = tot
                best_perm = perm
        for i, j in enumerate(best_perm):
            matched_pairs.append((pre_kin[i][0], post_kin[j][0], post_kin[j][4]))

    shelves = layout["shelves"]
    a_qual: list[str] = []
    b_qual: list[str] = []
    abnormal: list[str] = []

    for idx_m, (pre_tr, post_tr, t_gate) in enumerate(matched_pairs):
        code = pre_tr.label
        if sparse_miss_id and idx_m == 0:
            continue

        if ignore_audio:
            status = "PASS"
        else:
            status = _classify_gate_audio(audio_samples, sr, t_gate)

        sh_seq = [(fr, _in_shelf(x, y, shelves)) for fr, x, y in post_tr.history]
        if ignore_retraction:
            settled_sh = None
            cur_sh = None
            run_len = 0
            for _, sh_n in sh_seq:
                if sh_n is not None and sh_n == cur_sh:
                    run_len += 1
                elif sh_n is not None:
                    cur_sh = sh_n
                    run_len = 1
                else:
                    cur_sh = None
                    run_len = 0
                if run_len >= 7:
                    settled_sh = cur_sh
                    break
            final_sh = settled_sh
        else:
            last_fr, last_sh = sh_seq[-1]
            final_sh = last_sh if last_fr >= n_total_frames - 14 else None

        if status in ("REJECT", "MISS"):
            abnormal.append(code)
        elif status == "PASS":
            if final_sh == "A":
                a_qual.append(code)
            elif final_sh == "B":
                b_qual.append(code)

    a_qual.sort()
    b_qual.sort()
    abnormal.sort()

    out_text = (
        f"A区合格包裹：{', '.join(a_qual) if a_qual else '无'}\n"
        f"B区合格包裹：{', '.join(b_qual) if b_qual else '无'}\n"
        f"异常包裹：{', '.join(abnormal) if abnormal else '无'}\n"
    )
    (workdir / "分拣验收.txt").write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
