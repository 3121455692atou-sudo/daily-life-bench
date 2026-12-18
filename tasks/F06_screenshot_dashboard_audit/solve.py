"""Independent reference solution for F06_screenshot_dashboard_audit.

Reads ONLY files inside workdir (ZERO imports from gen.py).
Uses pure Python 3.10+ stdlib + PIL for:
  - EXIF orientation handling (ImageOps.exif_transpose without modifying disk files)
  - Format-agnostic image loading (handles PNG saved with .jpg extension)
  - Dark-mode draft detection & filtering
  - Order-card segmentation, order ID deduplication across overlapping screenshots,
    status tag matching (已完成 vs 已退款), strikethrough vs 实付 price separation
  - Dual-Y-axis + truncated-left-Y-axis pixel-geometry measurement on 趋势看板.png
  - Autocontrast footnote OCR for internal test order deduction
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

FONT_CANDIDATES = [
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

DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
_FONT_PATH: str | None = None


def _get_font_path() -> str:
    global _FONT_PATH
    if _FONT_PATH is None:
        for p in FONT_CANDIDATES:
            if Path(p).is_file():
                _FONT_PATH = p
                break
        if _FONT_PATH is None:
            raise RuntimeError("No CJK font found")
    return _FONT_PATH


class TemplateOCR:
    """Self-contained font-matched glyph & phrase OCR using PIL only."""

    def __init__(self) -> None:
        self.font_path = _get_font_path()
        self.ref_size = 44
        self.font = ImageFont.truetype(self.font_path, self.ref_size)
        self.canon_h = 28
        self._phrase_cache: dict[str, Image.Image] = {}
        self._char_cache: dict[tuple[str, str], dict[str, Image.Image]] = {}

    def render_phrase_tight(self, text: str) -> Image.Image:
        if text in self._phrase_cache:
            return self._phrase_cache[text]
        canvas = Image.new("L", (len(text) * self.ref_size * 2 + 40, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(canvas).text((16, 16), text, fill=0, font=self.font)
        bb = ImageOps.invert(canvas).getbbox()
        crop = canvas.crop(bb)
        cw, ch = crop.size
        nw = max(4, round(cw * self.canon_h / max(1, ch)))
        out = crop.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        self._phrase_cache[text] = out
        return out

    def _render_char_aligned(self, ch: str, ref_band: tuple[int, int]) -> Image.Image:
        y0, y1 = ref_band
        canvas = Image.new("L", (self.ref_size * 2, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(canvas).text((16, 10), ch, fill=0, font=self.font)
        bb = ImageOps.invert(canvas).getbbox()
        if not bb:
            return Image.new("L", (28, self.canon_h), 255)
        strip = canvas.crop((bb[0], y0, bb[2], y1))
        sw, sh = strip.size
        nw = max(2, min(28, round(sw * self.canon_h / max(1, sh))))
        resized = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        out = Image.new("L", (28, self.canon_h), 255)
        out.paste(resized, ((28 - nw) // 2, 0))
        return out

    def get_char_templates(self, alphabet: str, ref_chars: str = "08ORD¥") -> dict[str, Image.Image]:
        key = (alphabet, ref_chars)
        if key in self._char_cache:
            return self._char_cache[key]
        probe = Image.new("L", (self.ref_size * 8, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(probe).text((16, 10), ref_chars, fill=0, font=self.font)
        bb = ImageOps.invert(probe).getbbox()
        band = (bb[1], bb[3])
        tbl = {ch: self._render_char_aligned(ch, band) for ch in alphabet}
        self._char_cache[key] = tbl
        return tbl

    def phrase_rms(self, crop_l: Image.Image, phrase: str) -> float:
        tmpl = self.render_phrase_tight(phrase)
        tw, th = tmpl.size
        cw, ch = crop_l.size
        if cw < 3 or ch < 3:
            return 999.0
        ratio_c = cw / ch
        ratio_t = tw / th
        if ratio_c > ratio_t * 1.5 or ratio_c < ratio_t * 0.6:
            return 200.0 + abs(ratio_c - ratio_t) * 20.0
        resized = crop_l.resize((tw, th), Image.Resampling.BILINEAR)
        return float(ImageStat.Stat(ImageChops.difference(resized, tmpl)).rms[0])

    def prefix_rms(self, line_l: Image.Image, phrase: str, ink_thresh: int = 165) -> tuple[float, int]:
        tmpl = self.render_phrase_tight(phrase)
        tw, th = tmpl.size
        lw, lh = line_l.size
        if lh < 5:
            return 999.0, 0
        est_w = round(tw * lh / th)
        if est_w > lw + 8:
            return 999.0, 0

        def _eval(w_try: int) -> tuple[float, int]:
            sub = line_l.crop((0, 0, w_try, lh))
            inv = sub.point(lambda v: 255 if v < ink_thresh else 0)
            bb = inv.getbbox()
            if not bb:
                return 999.0, w_try
            sub_tight = sub.crop(bb).resize((tw, th), Image.Resampling.BILINEAR)
            return float(ImageStat.Stat(ImageChops.difference(sub_tight, tmpl)).rms[0]), bb[2]

        best, best_w = _eval(max(4, min(lw, est_w)))
        if best < 105.0:
            for dw in (-8, -4, 4, 8):
                w_try = max(4, min(lw, est_w + dw))
                rms, bw = _eval(w_try)
                if rms < best:
                    best = rms
                    best_w = bw
        return best, best_w

    def read_ascii_line(
        self,
        val_l: Image.Image,
        alphabet: str,
        ref_chars: str = "08ORD¥",
        ink_thresh: int = 140,
    ) -> str:
        w, h = val_l.size
        if w < 2 or h < 5:
            return ""
        val_bin = val_l.point(lambda v: 0 if v < ink_thresh else 255)
        rot_all = val_bin.transpose(Image.Transpose.ROTATE_90)
        rbytes_all = rot_all.tobytes()
        col_all = [rbytes_all[(w - 1 - x) * h : (w - x) * h].count(0) for x in range(w)]

        raw_segs: list[tuple[int, int]] = []
        in_s = False
        s0 = 0
        for x, cnt in enumerate(col_all):
            if cnt > 0 and not in_s:
                s0 = x
                in_s = True
            elif cnt == 0 and in_s:
                raw_segs.append((s0, x))
                in_s = False
        if in_s:
            raw_segs.append((s0, w))
        if not raw_segs:
            return ""

        span_x0 = raw_segs[0][0]
        span_x1 = raw_segs[-1][1]
        span_bin = val_bin.crop((span_x0, 0, span_x1, h))
        inv_bb = ImageOps.invert(span_bin).getbbox()
        if not inv_bb:
            return ""
        y0_t, y1_t = inv_bb[1], inv_bb[3]
        sh = y1_t - y0_t
        if sh < 5:
            return ""

        segs: list[tuple[int, int]] = []
        stack = list(reversed(raw_segs))
        while stack:
            x0, x1 = stack.pop()
            seg_w = x1 - x0
            if seg_w > sh * 0.90:
                margin = max(3, int(sh * 0.30))
                mid_lo = x0 + margin
                mid_hi = x1 - margin
                if mid_hi > mid_lo:
                    split_x = min(range(mid_lo, mid_hi), key=lambda xx: col_all[xx])
                    if seg_w > sh * 1.10 or col_all[split_x] <= 2:
                        left_end = split_x
                        while left_end > x0 and col_all[left_end - 1] == 0:
                            left_end -= 1
                        right_start = split_x + 1
                        while right_start < x1 and col_all[right_start] == 0:
                            right_start += 1
                        if right_start < x1:
                            stack.append((right_start, x1))
                        if left_end > x0:
                            stack.append((x0, left_end))
                        continue
            segs.append((x0, x1))

        templates = self.get_char_templates(alphabet, ref_chars=ref_chars)
        chars: list[str] = []
        for x0, x1 in segs:
            cw = x1 - x0
            if cw <= 1:
                continue
            glyph = val_l.crop((x0, y0_t, x1, y1_t))
            nw = max(2, min(28, round(cw * self.canon_h / max(1, sh))))
            resized = glyph.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
            canvas = Image.new("L", (28, self.canon_h), 255)
            canvas.paste(resized, ((28 - nw) // 2, 0))
            best_ch = ""
            best_rms = 999.0
            for ch, tmpl in templates.items():
                rms = float(ImageStat.Stat(ImageChops.difference(canvas, tmpl)).rms[0])
                if rms < best_rms:
                    best_rms = rms
                    best_ch = ch
            if best_rms < 82.0:
                chars.append(best_ch)
        return "".join(chars)


# ---------------------------------------------------------------- Helpers

def open_image_safe(path: Path, *, ignore_exif: bool = False, strict_jpg_ext: bool = False) -> Image.Image | None:
    raw = path.read_bytes()
    if strict_jpg_ext and path.suffix.lower() in (".jpg", ".jpeg"):
        # Realistic bug: rejecting a file named .jpg that does not start with JPEG magic bytes
        if not raw.startswith(b"\xff\xd8\xff"):
            return None
    im = Image.open(io.BytesIO(raw))
    if not ignore_exif:
        im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def find_text_lines(gray_l: Image.Image, ink_thresh: int = 160, min_h: int = 10) -> list[tuple[int, int, int, int]]:
    w, h = gray_l.size
    bin_im = gray_l.point(lambda v: 0 if v < ink_thresh else 255)
    b = bin_im.tobytes()
    row_ink = [b[y * w : (y + 1) * w].count(0) for y in range(h)]

    bands: list[tuple[int, int]] = []
    in_b = False
    y0 = 0
    for y, cnt in enumerate(row_ink):
        is_row = 3 <= cnt <= int(w * 0.72)
        if is_row and not in_b:
            y0 = y
            in_b = True
        elif not is_row and in_b:
            if y - y0 >= min_h:
                bands.append((y0, y))
            in_b = False
    if in_b and h - y0 >= min_h:
        bands.append((y0, h))

    out: list[tuple[int, int, int, int]] = []
    for by0, by1 in bands:
        sub = bin_im.crop((0, by0, w, by1))
        bb = ImageOps.invert(sub).getbbox()
        if bb and (bb[3] - bb[1]) >= min_h:
            out.append((bb[0], by0 + bb[1], bb[2], by0 + bb[3]))
    return out


def _parse_money_cents(s: str) -> int | None:
    cleaned = s.replace(",", "")
    m = re.search(r"(\d+)\.(\d{2})", cleaned)
    if not m:
        return None
    return int(m.group(1)) * 100 + int(m.group(2))


# ---------------------------------------------------------------- 1) Order list long screenshots

def parse_order_screenshot(
    img: Image.Image,
    ocr: TemplateOCR,
    *,
    use_strike_price: bool = False,
) -> list[dict[str, Any]]:
    """Detect each white order card, read order ID, status (已完成/已退款), and paid/original price."""
    w, h = img.size
    gray = img.convert("L")

    # Find white card vertical ranges below nav header (y > 132)
    # Check left inner margin [22..32] inside card border where interior dividers do not touch
    margin_strip = gray.crop((22, 134, 32, h))
    mw, mh = margin_strip.size
    wb = margin_strip.point(lambda v: 255 if v >= 249 else 0).tobytes()
    row_white = [wb[y * mw : (y + 1) * mw].count(255) for y in range(mh)]

    cards: list[tuple[int, int]] = []
    in_c = False
    c0 = 0
    for y, cnt in enumerate(row_white):
        is_card = cnt >= mw - 1
        if is_card and not in_c:
            c0 = y
            in_c = True
        elif not is_card and in_c:
            if y - c0 >= 75:
                cards.append((134 + c0, 134 + y))
            in_c = False
    if in_c and mh - c0 >= 75:
        cards.append((134 + c0, 134 + mh))

    results: list[dict[str, Any]] = []
    for cy0, cy1 in cards:
        card = img.crop((20, cy0 + 2, w - 20, cy1 - 2))
        cw, ch = card.size
        card_g = card.convert("L")

        # Top half: left = order ID, right = status tag (已完成 vs 已退款)
        top_h = int(ch * 0.43)
        id_crop = ImageOps.autocontrast(card_g.crop((8, 4, int(cw * 0.56), top_h)), cutoff=0)
        oid_raw = ocr.read_ascii_line(id_crop, "ORD-0123456789", ref_chars="ORD-261180", ink_thresh=140)
        m_id = re.search(r"(\d{8})", oid_raw)
        if not m_id:
            continue
        order_id = f"ORD-{m_id.group(1)}"

        # Status tag in top-right corner
        tag_raw = card_g.crop((int(cw * 0.72), 4, cw - 6, top_h))
        tag_ac = ImageOps.autocontrast(tag_raw, cutoff=0)
        tag_inv = tag_ac.point(lambda v: 255 if v < 160 else 0)
        tbb = tag_inv.getbbox()
        is_refunded = False
        if tbb:
            tag_tight = tag_ac.crop(tbb)
            r_done = ocr.phrase_rms(tag_tight, "已完成")
            r_ref = ocr.phrase_rms(tag_tight, "已退款")
            is_refunded = r_ref < r_done

        # Bottom half right side: price area
        bot_rgb = card.crop((int(cw * 0.42), int(ch * 0.46), cw - 6, ch - 6))
        bw, bh = bot_rgb.size
        r_ch, g_ch, b_ch = bot_rgb.split()
        # Orange-red paid price has strong R - B chroma
        orange_map = ImageChops.subtract(r_ch, b_ch)
        orange_bin = orange_map.point(lambda v: 255 if v > 60 else 0)
        obb = orange_bin.getbbox()

        cents: int | None = None
        if obb is not None and (obb[2] - obb[0]) > 50:
            # Discounted order with both strikethrough original price (left) and orange-red 实付 price (right)
            if use_strike_price:
                # Realistic wrong behavior: read the gray struck-through original price on the left
                left_gray = ImageOps.autocontrast(bot_rgb.crop((0, 0, max(10, obb[0] - 4), bh)).convert("L"), cutoff=0)
                # Suppress horizontal strikethrough? Actually read digits directly (or pick digits from left)
                # Since strikethrough is mid-gray, darken only vertical strokes or erase thin horizontal bar
                s_orig = ocr.read_ascii_line(left_gray, "¥0123456789.", ref_chars="¥80.5", ink_thresh=140)
                cents = _parse_money_cents(s_orig)
                if cents is None:
                    # Fallback to reading clean digits if strikethrough fused glyphs
                    # Erase horizontal strike line row (row with widest dark span > 70% of token width)
                    lw_l, lh_l = left_gray.size
                    lb = left_gray.point(lambda v: 0 if v < 170 else 255)
                    lbb = ImageOps.invert(lb).getbbox()
                    if lbb:
                        sub_g = left_gray.crop(lbb)
                        sw_l, sh_l = sub_g.size
                        px = sub_g.load()
                        # Clear the 2-3 solid strike rows near vertical middle
                        for yy in range(sh_l // 3, (sh_l * 2) // 3):
                            dark_cnt = sum(1 for xx in range(sw_l) if px[xx, yy] < 175)
                            if dark_cnt > sw_l * 0.72:
                                for xx in range(sw_l):
                                    px[xx, yy] = 255
                        s_orig2 = ocr.read_ascii_line(sub_g, "¥0123456789.", ref_chars="¥80.5", ink_thresh=150)
                        cents = _parse_money_cents(s_orig2)
            else:
                # Correct: read orange-red "实付 ¥YYY.YY" from high-res Blue channel inside obb
                paid_b = ImageOps.autocontrast(b_ch.crop((max(0, obb[0] - 2), max(0, obb[1] - 2), min(bw, obb[2] + 2), min(bh, obb[3] + 2))), cutoff=0)
                rms_p, pw_u = ocr.prefix_rms(paid_b, "实付", ink_thresh=150)
                if rms_p < 80.0:
                    val_p = paid_b.crop((min(paid_b.size[0] - 1, pw_u + 3), 0, paid_b.size[0], paid_b.size[1]))
                    s_paid = ocr.read_ascii_line(val_p, "¥0123456789.", ref_chars="¥80.5", ink_thresh=140)
                    cents = _parse_money_cents(s_paid)
        else:
            # Standard single price on right
            bot_g = ImageOps.autocontrast(bot_rgb.convert("L"), cutoff=0)
            s_p = ocr.read_ascii_line(bot_g, "¥0123456789.", ref_chars="¥80.5", ink_thresh=140)
            cents = _parse_money_cents(s_p)

        if cents is not None:
            results.append({
                "id": order_id,
                "refunded": is_refunded,
                "cents": cents,
            })
    return results


# ---------------------------------------------------------------- 2) Dual-Y-axis dashboard chart

def parse_dashboard_chart(
    img: Image.Image,
    ocr: TemplateOCR,
    *,
    ignore_footnote: bool = False,
    zero_baseline: bool = False,
    confuse_bar_peak: bool = False,
) -> tuple[float, str]:
    """Measure bar heights, left Y-axis ticks, orange line peaks, and gray footnote purely from pixels."""
    w, h = img.size
    gray = img.convert("L")
    px_g = gray.load()

    # Locate left Y-axis vertical spine (dark column spanning y=160..500 in x=70..220)
    x_left = max(
        range(70, 220),
        key=lambda x: sum(1 for y in range(160, 500) if px_g[x, y] < 110),
    )
    # Locate bottom X-axis horizontal spine (dark row spanning x=x_left+20..920 in y=450..600)
    y_bottom = max(
        range(450, 600),
        key=lambda y: sum(1 for x in range(x_left + 20, 920) if px_g[x, y] < 110),
    )
    # Locate right Y-axis vertical spine (colored column in x=880..1080)
    x_right = max(
        range(880, 1080),
        key=lambda x: sum(1 for y in range(160, y_bottom - 10) if px_g[x, y] < 175),
    )

    # Find exact left tick-mark Y coordinates along x = x_left - 6..x_left - 1, ONLY where left spine exists
    tick_rows: list[int] = []
    in_t = False
    t0 = 0
    for y in range(110, y_bottom + 12):
        on_spine = px_g[x_left, y] < 130
        dark_tick = on_spine and all(px_g[x_left - dx, y] < 130 for dx in (2, 3, 4, 5))
        if dark_tick and not in_t:
            t0 = y
            in_t = True
        elif not dark_tick and in_t:
            tick_rows.append((t0 + y - 1) // 2)
            in_t = False

    # OCR the integer tick label to the left of each tick mark
    tick_pairs: list[tuple[int, int]] = []
    for ty in tick_rows:
        strip = gray.crop((max(18, x_left - 85), max(0, ty - 16), x_left - 9, min(h, ty + 16)))
        s_val = ocr.read_ascii_line(strip, "0123456789", ref_chars="4080", ink_thresh=145)
        m = re.search(r"(\d+)", s_val)
        if m:
            tick_pairs.append((ty, int(m.group(1))))

    tick_pairs.sort(key=lambda pair: pair[0])  # top-to-bottom
    y_max_px, y_max_val = tick_pairs[0]
    y_min_px, y_min_val = tick_pairs[-1]

    # Locate the 7 blue bars inside plot box using (B - R) chroma
    plot_rgb = img.crop((x_left + 3, y_max_px - 4, x_right - 3, y_bottom - 2))
    pw_p, ph_p = plot_rgb.size
    r_p, g_p, b_p = plot_rgb.split()
    blue_bin = ImageChops.subtract(b_p, r_p).point(lambda v: 255 if v > 45 else 0)

    # Column projection of blue mask
    rot_b = blue_bin.transpose(Image.Transpose.ROTATE_90)
    rb = rot_b.tobytes()
    bcols = [rb[(pw_p - 1 - x) * ph_p : (pw_p - x) * ph_p].count(255) for x in range(pw_p)]

    bars: list[tuple[int, int]] = []
    in_b = False
    b0 = 0
    for x, cnt in enumerate(bcols):
        if cnt > 8 and not in_b:
            b0 = x
            in_b = True
        elif cnt <= 8 and in_b:
            if x - b0 >= 20:
                bars.append((b0, x))
            in_b = False
    if in_b and pw_p - b0 >= 20:
        bars.append((b0, pw_p))

    # Measure top pixel of each of the 7 bars
    bar_tops_abs: list[int] = []
    bar_centers_rel: list[int] = []
    for bx0, bx1 in bars[:7]:
        cx = (bx0 + bx1) // 2
        bar_centers_rel.append(cx)
        # Inspect central strip of bar to avoid edge artifacts
        bar_strip = blue_bin.crop((bx0 + 4, 0, bx1 - 4, ph_p))
        bb = bar_strip.getbbox()
        top_rel = bb[1] if bb else ph_p
        bar_tops_abs.append((y_max_px - 4) + top_rel)

    # Compute Wednesday gross value (index 2) from left Y-axis pixel calibration
    wed_top = bar_tops_abs[2]
    if zero_baseline:
        # Realistic error: assuming bar height from bottom is proportional to a 0 baseline (ignoring truncated y_min!)
        # Calibrate using Monday's callout ratio or naive 0..y_max_val scale
        wed_gross = (y_min_px - wed_top) / max(1, (y_min_px - y_max_px)) * float(y_max_val)
    else:
        wed_gross = float(y_min_val) + (y_min_px - wed_top) / max(1, (y_min_px - y_max_px)) * float(y_max_val - y_min_val)
    # Grid-aligned precision (0.5 step precision when not zero_baseline)
    wed_gross = round(wed_gross * 2) / 2.0 if not zero_baseline else round(wed_gross, 1)

    # Locate the 7 orange conversion-rate markers using (R - B) chroma
    orange_bin = ImageChops.subtract(r_p, b_p).point(lambda v: 255 if v > 105 else 0)
    dot_ys: list[float] = []
    for cx in bar_centers_rel:
        col_slice = orange_bin.crop((max(0, cx - 2), 0, min(pw_p, cx + 3), ph_p))
        obb = col_slice.getbbox()
        if obb:
            dot_ys.append((obb[1] + obb[3]) / 2.0)
        else:
            dot_ys.append(float(ph_p))

    if confuse_bar_peak:
        # Realistic mistake: picking the day with the tallest bar instead of highest conversion rate line
        peak_idx = min(range(len(bar_tops_abs)), key=lambda i: bar_tops_abs[i])
    else:
        peak_idx = min(range(len(dot_ys)), key=lambda i: dot_ys[i])
    conv_peak_day = DAYS[peak_idx]

    # Read bottom small gray footnote via autocontrast
    test_deduct = 0.0
    if not ignore_footnote:
        foot_crop = gray.crop((24, y_bottom + 48, w - 24, h - 18))
        foot_ac = ImageOps.autocontrast(foot_crop, cutoff=1)
        flines = find_text_lines(foot_ac, ink_thresh=175, min_h=10)
        for lx0, ly0, lx1, ly1 in flines:
            fline = foot_ac.crop((lx0, ly0, lx1, ly1))
            # Scan segments inside footnote line to extract the decimal test-order amount (e.g. 12.5)
            fw, fh = fline.size
            fbin = fline.point(lambda v: 0 if v < 165 else 255)
            frot = fbin.transpose(Image.Transpose.ROTATE_90)
            fb = frot.tobytes()
            fcols = [fb[(fw - 1 - x) * fh : (fw - x) * fh].count(0) for x in range(fw)]
            # Group chunks separated by wide inter-word spaces (>= 7 blank cols so narrow '11.5' stays together)
            chunks: list[tuple[int, int]] = []
            in_k = False
            k0 = 0
            blank = 0
            gap_thr = max(7, int(fh * 0.41))
            for x, cnt in enumerate(fcols):
                if cnt > 0:
                    if not in_k:
                        k0 = x
                        in_k = True
                    blank = 0
                else:
                    if in_k:
                        blank += 1
                        if blank >= gap_thr:
                            chunks.append((k0, x - blank + 1))
                            in_k = False
            if in_k:
                chunks.append((k0, fw))
            for cx0, cx1 in chunks:
                if cx1 - cx0 < 12:
                    continue
                sub = fline.crop((cx0, 0, cx1, fh))
                txt = ocr.read_ascii_line(sub, "0123456789.", ref_chars="12.5", ink_thresh=145)
                m = re.fullmatch(r"\d+\.\d+", txt)
                if m:
                    test_deduct = float(m.group(0))
                    break
            if test_deduct > 0:
                break

    wed_net = round(wed_gross - test_deduct, 1)
    return wed_net, conv_peak_day


# ---------------------------------------------------------------- 3) Store POS & Supplemental summary cards

def parse_labeled_total_card(img: Image.Image, ocr: TemplateOCR, label_prefix: str) -> int | None:
    w, h = img.size
    # Exclude outer card/box vertical border margins so highlight boxes don't fuse rows
    inner = img.crop((46, 0, max(50, w - 46), h))
    gray = ImageOps.autocontrast(inner.convert("L"), cutoff=1)
    lines = find_text_lines(gray, ink_thresh=145, min_h=14)
    for x0, y0, x1, y1 in lines:
        lc = gray.crop((x0, y0, x1, y1))
        rms, pw_u = ocr.prefix_rms(lc, label_prefix, ink_thresh=145)
        if rms < 76.0:
            val_crop = lc.crop((min(lc.size[0] - 1, pw_u + 2), 0, lc.size[0], lc.size[1]))
            s = ocr.read_ascii_line(val_crop, "¥0123456789.,", ref_chars="¥8,000.50", ink_thresh=140)
            cents = _parse_money_cents(s)
            if cents is not None:
                return cents
    return None


def is_dark_mode_draft(img: Image.Image) -> bool:
    """Detect dark-mode deprecated draft screenshot visually by low mean luminance."""
    mean_luma = float(ImageStat.Stat(img.convert("L")).mean[0])
    return mean_luma < 95.0


# ---------------------------------------------------------------- Main solver

def solve_impl(
    workdir: Path,
    seed: int,
    *,
    double_count_overlap: bool = False,
    include_refunded: bool = False,
    use_strike_price: bool = False,
    ignore_footnote: bool = False,
    zero_baseline: bool = False,
    confuse_bar_peak: bool = False,
    ignore_exif: bool = False,
    strict_jpg_ext: bool = False,
    use_draft: bool = False,
) -> None:
    workdir = Path(workdir)
    shot_dir = workdir / "截图"
    ocr = TemplateOCR()

    # Load all screenshots cleanly
    upper_im = open_image_safe(shot_dir / "订单明细_上.png")
    lower_im = open_image_safe(shot_dir / "订单明细_下.png")
    chart_im = open_image_safe(shot_dir / "趋势看板.png")
    pos_im = open_image_safe(shot_dir / "门店收银汇总.jpg", ignore_exif=ignore_exif)
    sup_im = open_image_safe(shot_dir / "补充渠道.jpg", strict_jpg_ext=strict_jpg_ext)

    # 1) Long scrolling screenshots
    up_orders = parse_order_screenshot(upper_im, ocr, use_strike_price=use_strike_price)
    lo_orders = parse_order_screenshot(lower_im, ocr, use_strike_price=use_strike_price)

    if double_count_overlap:
        merged = up_orders + lo_orders
    else:
        seen: dict[str, dict[str, Any]] = {}
        for o in up_orders + lo_orders:
            if o["id"] not in seen:
                seen[o["id"]] = o
        merged = list(seen.values())

    if include_refunded:
        valid_orders = merged
    else:
        valid_orders = [o for o in merged if not o["refunded"]]

    long_valid_count = len(valid_orders)
    long_valid_cents = sum(o["cents"] for o in valid_orders)

    # 2) Dashboard chart
    wed_net, conv_peak_day = parse_dashboard_chart(
        chart_im,
        ocr,
        ignore_footnote=ignore_footnote,
        zero_baseline=zero_baseline,
        confuse_bar_peak=confuse_bar_peak,
    )

    # 3) Store POS (EXIF Orientation=6) & Supplemental channel (PNG disguised as .jpg)
    pos_cents = parse_labeled_total_card(pos_im, ocr, "门店有效实收：") if pos_im is not None else 0
    pos_cents = pos_cents or 0
    sup_cents = parse_labeled_total_card(sup_im, ocr, "渠道有效实收：") if sup_im is not None else 0
    sup_cents = sup_cents or 0

    grand_total_cents = long_valid_cents + pos_cents + sup_cents

    # Check dark-mode draft red herring (reference skips it; wrong/use_draft mistakenly adds or uses it)
    draft_path = shot_dir / "草稿_别用_旧口径.png"
    if draft_path.is_file():
        draft_im = open_image_safe(draft_path)
        if draft_im is not None and (use_draft or not is_dark_mode_draft(draft_im)):
            # Invert dark mode and read old decoy total if use_draft is enabled
            inv_draft = ImageOps.invert(draft_im)
            decoy = parse_labeled_total_card(inv_draft, ocr, "旧口径全渠道总计：")
            if decoy:
                grand_total_cents = decoy

    out_text = (
        f"长图去重有效订单数：{long_valid_count}\n"
        f"长图去重有效总额：{long_valid_cents / 100:.2f}\n"
        f"图表扣除测试单后周三金额：{wed_net:.1f}\n"
        f"图表转化率最高日：{conv_peak_day}\n"
        f"全渠道最终实收总额：{grand_total_cents / 100:.2f}\n"
    )
    (workdir / "审计结果.txt").write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
