"""Reference solution for F03 (video_tutorial_steps).

Strictly independent: reads only files in workdir (`初始配置.json` and `配置演示.mp4`),
never imports from gen.py. Decodes all video frames via ffmpeg, detects save-confirmation
toast events, active sidebar tab, toggle switches, slider thumb position, and input-box
digits purely from decoded RGB frames.
"""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lib.common import dump_json, run


def _probe_video(mp4: Path) -> tuple[int, int, float]:
    p = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate",
        "-of", "json", str(mp4),
    ], timeout=20)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {p.stderr}")
    s = json.loads(p.stdout)["streams"][0]
    w, h = int(s["width"]), int(s["height"])
    num, den = s["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    return w, h, fps


def _find_sans_font() -> str | None:
    candidates = [
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ]
    for c in candidates:
        if Path(c).is_file():
            return c
    usr = Path("/usr/share/fonts")
    if usr.is_dir():
        for pat in ("*Sans*.ttf", "*Sans*.ttc", "*.ttf", "*.ttc"):
            hits = sorted(usr.rglob(pat))
            if hits:
                return str(hits[0])
    return None


def _build_digit_templates(tw: int = 16, th: int = 24) -> dict[str, tuple[list[float], float]]:
    """Build normalized 0-9 digit shape templates + aspect ratios from system sans font."""
    fpath = _find_sans_font()
    font = ImageFont.truetype(fpath, 28) if fpath else ImageFont.load_default()
    out: dict[str, tuple[list[float], float]] = {}
    for d in "0123456789":
        im = Image.new("L", (56, 56), 255)
        ImageDraw.Draw(im).text((10, 8), d, fill=0, font=font)
        px = im.load()
        xs, ys = [], []
        for y in range(56):
            for x in range(56):
                if px[x, y] < 160:
                    xs.append(x)
                    ys.append(y)
        x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
        aspect = (x1 - x0) / max(1.0, float(y1 - y0))
        crop = im.crop((x0, y0, x1, y1)).resize((tw, th), Image.Resampling.BILINEAR)
        vec = [1.0 - b / 255.0 for b in crop.tobytes()]
        out[d] = (vec, aspect)
    return out


def _cos_sim(a: list[float], b: list[float]) -> float:
    num = 0.0
    da = 0.0
    db = 0.0
    for x, y in zip(a, b):
        num += x * y
        da += x * x
        db += y * y
    return num / (math.sqrt(da * db) + 1e-9)


def _detect_toast(raw: bytes, w: int, h: int) -> str | None:
    """Detect green '已保存' or amber '已取消' toast banner in the top-right header bar."""
    green = 0
    amber = 0
    x0, x1 = int(w * 0.57), int(w * 0.96)
    y0, y1 = int(h * 0.035), int(h * 0.105)
    for y in range(y0, y1, 6):
        row_off = y * w * 3
        for x in range(x0, x1, 10):
            i = row_off + x * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if g > 130 and (g - r) > 70 and (g - b) > 45:
                green += 1
            elif r > 180 and 90 < g < 160 and b < 60:
                amber += 1
    if green >= 24:
        return "saved"
    if amber >= 24:
        return "cancelled"
    return None


def _is_modal_dimmed(raw: bytes, w: int, h: int) -> bool:
    """Check if the white topbar background is dimmed by a modal overlay."""
    # Sample left side of topbar (around x=240..360, y=10..18) which is pure white normally
    bright = 0
    total = 0
    for y in range(8, 16, 2):
        off = y * w * 3
        for x in range(240, 360, 8):
            i = off + x * 3
            if raw[i] > 210 and raw[i + 1] > 210 and raw[i + 2] > 210:
                bright += 1
            total += 1
    return bright < total * 0.5


def _detect_sidebar_width(raw: bytes, w: int, h: int) -> int:
    """Locate the dark left sidebar edge dynamically from a normal frame."""
    y = int(h * 0.85)
    off = y * w * 3
    for x in range(80, int(w * 0.4)):
        i = off + x * 3
        if raw[i] > 180 and raw[i + 1] > 180 and raw[i + 2] > 180:
            return x
    return 200


def _detect_active_tab(raw: bytes, w: int, h: int, sidebar_w: int) -> int | None:
    """Detect which of the 3 sidebar tabs (0, 1, 2) has the active blue highlight."""
    # Scan vertical strips inside sidebar to find blue highlight band centroid
    ys = []
    for y in range(int(h * 0.16), int(h * 0.62), 2):
        off = y * w * 3
        blue_cols = 0
        for x in range(20, max(30, sidebar_w - 20), 6):
            i = off + x * 3
            r, g, b = raw[i], raw[i + 1], raw[i + 2]
            if b > 170 and (b - r) > 110 and g < 150:
                blue_cols += 1
        if blue_cols >= 8:
            ys.append(y)
    if not ys:
        return None
    ymid = sum(ys) / len(ys)
    # 3 equally spaced tab bands roughly around y=115, 175, 235
    if ymid < 145:
        return 0
    if ymid < 205:
        return 1
    return 2


def _find_input_interior(im: Image.Image, search_box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Find the interior bounding box of a white bordered input box within search_box."""
    sx0, sy0, sx1, sy1 = search_box
    px = im.load()

    # Locate top & bottom horizontal border lines (continuous non-white pixels)
    horiz_rows = []
    for y in range(sy0, sy1):
        border_px = 0
        for x in range(sx0, sx1):
            r, g, b = px[x, y]
            # Border is slate gray (~148,163,184) or focus blue (~37,99,235)
            if max(r, g, b) < 220 and min(r, g, b) > 20:
                border_px += 1
        if border_px > (sx1 - sx0) * 0.45:
            horiz_rows.append(y)
    if len(horiz_rows) >= 2:
        y_top, y_bot = min(horiz_rows), max(horiz_rows)
    else:
        y_top, y_bot = sy0 + 6, sy1 - 6

    vert_cols = []
    for x in range(sx0, sx1):
        border_px = 0
        for y in range(y_top, y_bot + 1):
            r, g, b = px[x, y]
            if max(r, g, b) < 220 and min(r, g, b) > 20:
                border_px += 1
        if border_px > (y_bot - y_top) * 0.45:
            vert_cols.append(x)
    if len(vert_cols) >= 2:
        x_left, x_right = min(vert_cols), max(vert_cols)
    else:
        x_left, x_right = sx0 + 6, sx1 - 6

    return (x_left + 5, y_top + 5, x_right - 5, y_bot - 5)


def _read_digits_from_box(im: Image.Image, search_box: tuple[int, int, int, int],
                          templates: dict[str, tuple[list[float], float]]) -> int | None:
    """Segment dark digit blobs inside an input box and classify each via template cosine similarity."""
    x0, y0, x1, y1 = _find_input_interior(im, search_box)
    if x1 <= x0 or y1 <= y0:
        return None
    crop_l = im.crop((x0, y0, x1, y1)).convert("L")
    cw, ch = crop_l.size
    px = crop_l.load()

    # Column projection of dark text pixels (exclude thin vertical blue caret if any by checking gray)
    rgb_crop = im.crop((x0, y0, x1, y1))
    rpx = rgb_crop.load()
    active_cols = []
    for x in range(cw):
        dark = 0
        for y in range(ch):
            r, g, b = rpx[x, y]
            # Text is dark neutral (r,g,b all < 140); blue caret has b > 170
            if r < 145 and g < 145 and b < 145:
                dark += 1
        active_cols.append(dark >= 1)

    spans: list[tuple[int, int]] = []
    in_span = False
    st = 0
    for x, act in enumerate(active_cols):
        if act and not in_span:
            st = x
            in_span = True
        elif not act and in_span:
            if x - st >= 3:
                spans.append((st, x))
            in_span = False
    if in_span and cw - st >= 3:
        spans.append((st, cw))

    if not spans:
        return None

    digits: list[str] = []
    for sx, ex in spans:
        ys = []
        xs = []
        for y in range(ch):
            for x in range(sx, ex):
                r, g, b = rpx[x, y]
                if r < 155 and g < 155 and b < 155:
                    xs.append(x)
                    ys.append(y)
        if len(xs) < 8:
            continue
        bx0, bx1, by0, by1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
        bh = by1 - by0
        bw = bx1 - bx0
        if bh < 8:
            continue
        aspect = bw / float(bh)
        sub = crop_l.crop((bx0, by0, bx1, by1)).resize((16, 24), Image.Resampling.BILINEAR)
        vec = [1.0 - v / 255.0 for v in sub.tobytes()]

        best_d = "0"
        best_score = -1e9
        for d, (tvec, taspect) in templates.items():
            sc = _cos_sim(vec, tvec) - 0.18 * abs(aspect - taspect)
            if sc > best_score:
                best_score = sc
                best_d = d
        digits.append(best_d)

    if not digits:
        return None
    return int("".join(digits))


def _read_toggle(im: Image.Image, row_box: tuple[int, int, int, int]) -> bool:
    """Detect toggle switch ON/OFF state from active blue pill color and white knob side."""
    x0, y0, x1, y1 = row_box
    px = im.load()
    blue_cnt = 0
    gray_cnt = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b = px[x, y]
            if b > 170 and (b - r) > 100 and g < 145:
                blue_cnt += 1
            elif 120 <= r <= 178 and 130 <= g <= 188 and 150 <= b <= 205 and (b - r) < 45:
                gray_cnt += 1
    return blue_cnt > gray_cnt


def _read_slider_value(im: Image.Image, track_region: tuple[int, int, int, int],
                       readout_region: tuple[int, int, int, int],
                       templates: dict[str, tuple[list[float], float]]) -> int | None:
    """Measure slider value from knob/fill geometry along horizontal track + readout box."""
    # 1. Track geometry: find horizontal line of track/fill pixels
    tx0, ty0, tx1, ty1 = track_region
    px = im.load()
    best_y = (ty0 + ty1) // 2
    best_span = 0
    for y in range(ty0, ty1):
        cols = [
            x for x in range(tx0, tx1)
            if (px[x, y][2] > 170 and px[x, y][2] - px[x, y][0] > 90)
            or (185 <= px[x, y][0] <= 218 and 195 <= px[x, y][1] <= 228 and 210 <= px[x, y][2] <= 240)
        ]
        if len(cols) > best_span:
            best_span = len(cols)
            best_y = y

    track_cols = []
    blue_cols = []
    for x in range(tx0, tx1):
        r, g, b = px[x, best_y]
        is_blue = b > 165 and (b - r) > 90
        is_gray = 185 <= r <= 222 and 195 <= g <= 232 and 208 <= b <= 242
        if is_blue or is_gray:
            track_cols.append(x)
        if is_blue:
            blue_cols.append(x)

    geom_val: int | None = None
    if len(track_cols) >= 80 and blue_cols:
        # Track endpoints x_min..x_max correspond to 10..100 Mbps
        x_start = min(track_cols)
        x_end = max(track_cols)
        # Blue border of circular thumb extends right to knob_x + 11, left to knob_x - 11;
        # Find circular thumb center by checking the top/bottom rim of thumb (y = best_y - 10)
        rim_cols = []
        for dy in (-10, -9, 9, 10):
            ry = best_y + dy
            if 0 <= ry < im.height:
                for x in range(tx0, tx1):
                    r, g, b = px[x, ry]
                    if b > 150 and (b - r) > 85:
                        rim_cols.append(x)
        if rim_cols:
            knob_x = sum(rim_cols) / len(rim_cols)
        else:
            knob_x = max(blue_cols) - 10.0
        span = max(1.0, float(x_end - x_start))
        geom_val = int(round(10.0 + 90.0 * (knob_x - x_start) / span))
        geom_val = max(10, min(100, geom_val))

    readout_val = _read_digits_from_box(im, readout_region, templates)
    if readout_val is not None and 10 <= readout_val <= 100:
        if geom_val is None or abs(readout_val - geom_val) <= 3:
            return readout_val
    return geom_val if geom_val is not None else readout_val


def _read_tab_controls(im: Image.Image, tab: int,
                       templates: dict[str, tuple[list[float], float]]) -> dict[str, Any]:
    """Read all visible form control values on the currently active tab."""
    out: dict[str, Any] = {}
    row0_input = (504, 120, 690, 176)
    row1_toggle = (506, 212, 588, 256)
    row2_slider = (504, 300, 704, 334)
    row2_readout = (704, 288, 812, 344)

    if tab == 0:
        v = _read_digits_from_box(im, row0_input, templates)
        if v is not None:
            out["port"] = v
        out["tls_enabled"] = _read_toggle(im, row1_toggle)
    elif tab == 1:
        v = _read_digits_from_box(im, row0_input, templates)
        if v is not None:
            out["retention_days"] = v
        out["auto_prune"] = _read_toggle(im, row1_toggle)
        sv = _read_slider_value(im, row2_slider, row2_readout, templates)
        if sv is not None:
            out["bandwidth_limit_mbps"] = sv
    elif tab == 2:
        v = _read_digits_from_box(im, row0_input, templates)
        if v is not None:
            out["retry_count"] = v
        out["webhook_alert"] = _read_toggle(im, row1_toggle)
    return out


def solve_impl(workdir: Path, seed: int, *,
               ignore_cancel: bool = False,
               cutoff_sec: float | None = None,
               slider_peak: bool = False) -> None:
    init_path = workdir / "初始配置.json"
    mp4_path = workdir / "配置演示.mp4"
    cfg: dict[str, Any] = json.loads(init_path.read_text(encoding="utf-8"))

    w, h, fps = _probe_video(mp4_path)
    frame_size = w * h * 3
    templates = _build_digit_templates()

    proc = subprocess.Popen(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", str(mp4_path),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None

    sidebar_w: int | None = None
    prev_toast: str | None = None
    pending_save_countdown = -1
    max_slider_seen: int | None = None
    last_clean_frame_by_tab: dict[int, bytes] = {}
    cancelled_captured: set[int] = set()
    frame_idx = 0

    try:
        while True:
            raw = proc.stdout.read(frame_size)
            if len(raw) < frame_size:
                break
            t_sec = frame_idx / fps
            if cutoff_sec is not None and t_sec > cutoff_sec:
                break

            if sidebar_w is None and not _is_modal_dimmed(raw, w, h):
                sidebar_w = _detect_sidebar_width(raw, w, h)

            if sidebar_w is not None:
                toast = _detect_toast(raw, w, h)

                # Only do heavier per-frame tab inspection when needed
                need_tab = (
                    toast is not None
                    or pending_save_countdown >= 0
                    or (slider_peak and frame_idx % 3 == 0)
                    or (ignore_cancel and frame_idx % 4 == 0)
                )
                if need_tab and not _is_modal_dimmed(raw, w, h):
                    tab = _detect_active_tab(raw, w, h, sidebar_w)

                    # Track peak slider value if simulating the slider-peak mistake
                    if slider_peak and tab == 1 and frame_idx % 3 == 0:
                        im_tmp = Image.frombytes("RGB", (w, h), raw)
                        sv = _read_slider_value(
                            im_tmp, (504, 300, 704, 334), (704, 288, 812, 344), templates
                        )
                        if sv is not None and (max_slider_seen is None or sv > max_slider_seen):
                            max_slider_seen = sv

                    # Keep pre-cancel snapshot if simulating ignore_cancel mistake
                    if ignore_cancel and tab == 1 and toast is None and frame_idx % 4 == 0:
                        last_clean_frame_by_tab[tab] = raw

                    # Rising edge of green '已保存' banner -> wait 2 frames for UI stability, then commit
                    if toast == "saved" and prev_toast != "saved":
                        pending_save_countdown = 2
                    if pending_save_countdown == 0 and tab is not None:
                        im = Image.frombytes("RGB", (w, h), raw)
                        vals = _read_tab_controls(im, tab, templates)
                        for k, v in vals.items():
                            if k in cfg:
                                if ignore_cancel and tab == 1 and k in ("retention_days", "auto_prune") and tab in cancelled_captured:
                                    continue
                                cfg[k] = v
                        pending_save_countdown = -1
                    elif pending_save_countdown > 0:
                        pending_save_countdown -= 1

                    # If simulating ignore_cancel, treat cancelled edits as committed
                    if ignore_cancel and toast == "cancelled" and prev_toast != "cancelled":
                        if tab is not None and tab in last_clean_frame_by_tab:
                            im_pre = Image.frombytes("RGB", (w, h), last_clean_frame_by_tab[tab])
                            vals = _read_tab_controls(im_pre, tab, templates)
                            for k, v in vals.items():
                                if k in cfg:
                                    cfg[k] = v
                            cancelled_captured.add(tab)
                prev_toast = toast
            frame_idx += 1
    finally:
        proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
        proc.wait()

    if slider_peak and max_slider_seen is not None:
        cfg["bandwidth_limit_mbps"] = max_slider_seen

    (workdir / "最终配置.json").write_text(dump_json(cfg) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
