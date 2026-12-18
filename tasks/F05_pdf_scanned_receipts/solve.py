"""Independent reference solution for F05_pdf_scanned_receipts.

Reads ONLY files in workdir (ZERO imports from gen.py).
Uses pure Python 3.10+ stdlib + PIL for:
  - PDF 1.4 /DCTDecode image stream extraction
  - Paper-sheet cropping and 0/90/180/270 orientation detection
  - Red-channel extraction + paper autocontrast (handles thermal fade & red stamp suppression)
  - Red-chroma (R - G, R - B) detection for VOID stamp vs red-pen annotation
  - Projection-based line/character segmentation + font-matched glyph/phrase recognition
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from lib.common import read_text_any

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


# ---------------------------------------------------------------- PDF JPEG stream extractor

def extract_pdf_images(pdf_path: Path) -> list[Image.Image]:
    """Extract embedded JPEG page images in exact page order from a standard PDF 1.4."""
    data = pdf_path.read_bytes()

    # Map object number -> raw object body (header + optional stream)
    # Locate all `N 0 obj` positions safely
    obj_starts = [(m.start(), int(m.group(1)), m.end()) for m in re.finditer(rb"(?:^|\n)(\d+)\s+0\s+obj\b", data)]
    objs: dict[int, bytes] = {}
    for i, (_, num, body_start) in enumerate(obj_starts):
        end_limit = obj_starts[i + 1][0] if i + 1 < len(obj_starts) else len(data)
        chunk = data[body_start:end_limit]
        eidx = chunk.rfind(b"endobj")
        objs[num] = chunk[:eidx] if eidx != -1 else chunk

    # Find /Type /Pages and its /Kids order
    page_nums: list[int] = []
    for body in objs.values():
        if b"/Type /Pages" in body and b"/Kids" in body:
            m = re.search(rb"/Kids\s*\[([^\]]+)\]", body)
            if m:
                page_nums = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", m.group(1))]
                break

    images: list[Image.Image] = []
    for pnum in page_nums:
        pbody = objs.get(pnum, b"")
        m_im = re.search(rb"/XObject\s*<<[^>]*/Im\w*\s+(\d+)\s+0\s+R", pbody)
        if not m_im:
            continue
        im_num = int(m_im.group(1))
        im_body = objs.get(im_num, b"")
        m_len = re.search(rb"/Length\s+(\d+)", im_body)
        m_st = re.search(rb"stream\r?\n", im_body)
        if not m_len or not m_st:
            continue
        length = int(m_len.group(1))
        start = m_st.end()
        jpg_bytes = im_body[start : start + length]
        im = Image.open(io.BytesIO(jpg_bytes)).convert("RGB")
        images.append(im)
    return images


# ---------------------------------------------------------------- Template OCR engine

class TemplateOCR:
    """Self-contained template matcher built using the host system CJK font."""

    def __init__(self) -> None:
        self.font_path = _get_font_path()
        self.ref_size = 44
        self.font = ImageFont.truetype(self.font_path, self.ref_size)
        self.canon_h = 28
        self._phrase_cache: dict[str, Image.Image] = {}
        self._char_cache: dict[tuple[str, str], dict[str, Image.Image]] = {}

        # Reference vertical metrics using tall digit '8' and CJK char '单'
        probe = Image.new("L", (240, 100), 255)
        ImageDraw.Draw(probe).text((10, 10), "80N单据", fill=0, font=self.font)
        inv = ImageOps.invert(probe)
        bb = inv.getbbox()
        self.ref_y0 = bb[1]
        self.ref_y1 = bb[3]
        self.ref_lh = max(1, self.ref_y1 - self.ref_y0)

    def render_phrase_tight(self, text: str) -> Image.Image:
        """Render a phrase cropped to tight ink bbox and scaled to canon_h height."""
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
        """Render a single character keeping its exact vertical position within ref_band, centered in 36x36."""
        y0, y1 = ref_band
        lh = max(1, y1 - y0)
        canvas = Image.new("L", (self.ref_size * 2, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(canvas).text((16, 10), ch, fill=0, font=self.font)
        bb = ImageOps.invert(canvas).getbbox()
        if not bb:
            return Image.new("L", (36, 36), 255)
        # Keep vertical band [y0, y1], tight horizontal [bb[0], bb[2]]
        strip = canvas.crop((bb[0], y0, bb[2], y1))
        sw, sh = strip.size
        nw = max(2, min(28, round(sw * self.canon_h / max(1, sh))))
        resized = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        out = Image.new("L", (28, self.canon_h), 255)
        out.paste(resized, ((28 - nw) // 2, 0))
        return out

    def get_char_templates(self, alphabet: str, ref_chars: str = "08N¥") -> dict[str, Image.Image]:
        key = (alphabet, ref_chars)
        if key in self._char_cache:
            return self._char_cache[key]
        probe = Image.new("L", (self.ref_size * 6, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(probe).text((16, 10), ref_chars, fill=0, font=self.font)
        bb = ImageOps.invert(probe).getbbox()
        band = (bb[1], bb[3])
        tbl = {ch: self._render_char_aligned(ch, band) for ch in alphabet}
        self._char_cache[key] = tbl
        return tbl

    def phrase_rms(self, crop_l: Image.Image, phrase: str) -> float:
        """Compare a tight-cropped grayscale image against a rendered phrase."""
        tmpl = self.render_phrase_tight(phrase)
        tw, th = tmpl.size
        cw, ch = crop_l.size
        if cw < 3 or ch < 3:
            return 999.0
        # Penalize huge aspect-ratio mismatch
        ratio_c = cw / ch
        ratio_t = tw / th
        if ratio_c > ratio_t * 1.45 or ratio_c < ratio_t * 0.65:
            return 200.0 + abs(ratio_c - ratio_t) * 20.0
        resized = crop_l.resize((tw, th), Image.Resampling.BILINEAR)
        diff = ImageChops.difference(resized, tmpl)
        return float(ImageStat.Stat(diff).rms[0])

    def prefix_rms(self, line_l: Image.Image, phrase: str) -> tuple[float, int]:
        """Match phrase at the start of a tightly-vertically-cropped text line. Returns (rms, pixel_width_used)."""
        tmpl = self.render_phrase_tight(phrase)
        tw, th = tmpl.size
        lw, lh = line_l.size
        if lh < 5:
            return 999.0, 0
        # Expected width in original line pixels
        est_w = round(tw * lh / th)
        if est_w > lw + 6:
            return 999.0, 0
        # Fast check at dw=0 first; only refine (-3, -1, 1, 3) if promising
        def _eval(w_try: int) -> tuple[float, int]:
            sub = line_l.crop((0, 0, w_try, lh))
            inv = sub.point(lambda v: 255 if v < 165 else 0)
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
        ref_chars: str = "08N¥",
        ink_thresh: int = 135,
        stop_on_wide_gap: bool = False,
    ) -> str:
        """Segment a single-line ASCII/digit crop into characters and recognize each."""
        w, h = val_l.size
        if w < 3 or h < 5:
            return ""
        # Horizontal segmentation first so trailing CJK annotations (after a wide gap) never skew vertical metrics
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

        # If requested, stop at first wide gap (e.g., before Chinese parenthetical remarks)
        if stop_on_wide_gap:
            kept: list[tuple[int, int]] = []
            for seg in raw_segs:
                if kept and (seg[0] - kept[-1][1]) > h * 0.48:
                    break
                kept.append(seg)
            raw_segs = kept
            if not raw_segs:
                return ""

        # Tighten vertical bounds strictly over the kept horizontal token span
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

        # Recursively split any merged glyph blob at its minimum-ink valley
        segs: list[tuple[int, int]] = []
        stack = list(reversed(raw_segs))
        while stack:
            x0, x1 = stack.pop()
            seg_w = x1 - x0
            if seg_w > sh * 0.88:
                margin = max(4, int(sh * 0.30))
                mid_lo = x0 + margin
                mid_hi = x1 - margin
                if mid_hi > mid_lo:
                    split_x = min(range(mid_lo, mid_hi), key=lambda xx: col_all[xx])
                    # Split if clearly multi-char (>1.08*sh) OR deep anti-alias touch valley (<=2 px)
                    if seg_w > sh * 1.08 or col_all[split_x] <= 2:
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
            if best_rms < 85.0:
                chars.append(best_ch)
        return "".join(chars)


# ---------------------------------------------------------------- Image processing helpers

def find_paper_crop(img: Image.Image) -> Image.Image:
    """Detect the bright scanned receipt sheet inside the darker scanner bed."""
    w, h = img.size
    small = img.convert("L").resize((max(1, w // 4), max(1, h // 4)), Image.Resampling.BILINEAR)
    sw, sh = small.size
    b = small.point(lambda v: 255 if v > 150 else 0).tobytes()
    row_bright = [b[y * sw : (y + 1) * sw].count(255) for y in range(sh)]
    ys = [y for y, c in enumerate(row_bright) if c > sw * 0.35]
    if not ys:
        return img
    y0, y1 = ys[0], ys[-1]

    sub = small.crop((0, y0, sw, y1 + 1))
    rot = sub.point(lambda v: 255 if v > 150 else 0).transpose(Image.Transpose.ROTATE_90)
    rh = y1 - y0 + 1
    rb = rot.tobytes()
    col_bright = [rb[(sw - 1 - x) * rh : (sw - x) * rh].count(255) for x in range(sw)]
    xs = [x for x, c in enumerate(col_bright) if c > rh * 0.35]
    if not xs:
        return img
    x0, x1 = xs[0], xs[-1]

    pad = 12
    px0 = max(0, x0 * 4 + pad)
    py0 = max(0, y0 * 4 + pad)
    px1 = min(w, (x1 + 1) * 4 - pad)
    py1 = min(h, (y1 + 1) * 4 - pad)
    if px1 - px0 < 200 or py1 - py0 < 200:
        return img
    return img.crop((px0, py0, px1, py1))


def extract_black_channel(paper_rgb: Image.Image) -> Image.Image:
    """Use Red channel + autocontrast: suppresses red stamps/pen AND rescues pale thermal text."""
    r = paper_rgb.getchannel("R")
    return ImageOps.autocontrast(r, cutoff=1)


def extract_red_map(paper_rgb: Image.Image) -> Image.Image:
    """Isolate red chroma: min(R - G, R - B). High on red stamp/pen, ~0 on paper & black ink."""
    r, g, b = paper_rgb.split()
    return ImageChops.darker(ImageChops.subtract(r, g), ImageChops.subtract(r, b))


def find_text_lines(gray_l: Image.Image, ink_thresh: int = 150, min_h: int = 12) -> list[tuple[int, int, int, int]]:
    """Find horizontal text lines (x0, y0, x1, y1), filtering out thin rules and header bars."""
    w, h = gray_l.size
    bin_im = gray_l.point(lambda v: 0 if v < ink_thresh else 255)
    b = bin_im.tobytes()
    row_ink = [b[y * w : (y + 1) * w].count(0) for y in range(h)]

    bands: list[tuple[int, int]] = []
    in_b = False
    y0 = 0
    for y, cnt in enumerate(row_ink):
        # Ignore tiny isolated dust or very wide solid horizontal rule (> 62% width)
        is_text_row = 6 <= cnt <= int(w * 0.60)
        if is_text_row and not in_b:
            y0 = y
            in_b = True
        elif not is_text_row and in_b:
            if y - y0 >= min_h:
                bands.append((y0, y))
            in_b = False
    if in_b and h - y0 >= min_h:
        bands.append((y0, h))

    lines: list[tuple[int, int, int, int]] = []
    for by0, by1 in bands:
        sub = bin_im.crop((0, by0, w, by1))
        # Find tight horizontal bounds excluding left punch-hole margin (< 40px)
        sub_mid = sub.crop((36, 0, w - 20, by1 - by0))
        bb = ImageOps.invert(sub_mid).getbbox()
        if not bb:
            continue
        x0 = 36 + bb[0]
        x1 = 36 + bb[2]
        y0_t = by0 + bb[1]
        y1_t = by0 + bb[3]
        if y1_t - y0_t >= min_h and x1 - x0 >= 30:
            lines.append((x0, y0_t, x1, y1_t))
    return lines


def detect_and_upright(
    raw_img: Image.Image,
    ocr: TemplateOCR,
    skip_rotated: bool = False,
) -> tuple[Image.Image | None, int]:
    """Detect orientation (0/90/180/270) purely visually and return upright cropped paper + detected rotation."""
    w, h = raw_img.size
    is_landscape = w > h
    if is_landscape:
        if skip_rotated:
            return None, 90
        candidates = [
            (90, raw_img.transpose(Image.Transpose.ROTATE_270)),
            (270, raw_img.transpose(Image.Transpose.ROTATE_90)),
        ]
    else:
        candidates = [
            (0, raw_img),
            (180, raw_img.transpose(Image.Transpose.ROTATE_180)),
        ]

    best_rot = 0
    best_paper = None
    best_score = 999.0

    for rot, cand in candidates:
        paper = find_paper_crop(cand)
        black = extract_black_channel(paper)
        pw, ph = black.size
        # Check text lines in upper 42% for label "单据号："
        upper = black.crop((0, 0, pw, int(ph * 0.42)))
        lines = find_text_lines(upper, ink_thresh=150, min_h=14)
        score = 999.0
        for x0, y0, x1, y1 in lines:
            line_crop = upper.crop((x0, y0, x1, y1))
            rms, _ = ocr.prefix_rms(line_crop, "单据号：")
            if rms < score:
                score = rms
        if score < best_score:
            best_score = score
            best_rot = rot
            best_paper = paper

    if skip_rotated and best_rot != 0:
        return None, best_rot
    return best_paper, best_rot


def parse_receipt_page(
    raw_img: Image.Image,
    ocr: TemplateOCR,
    skip_rotated: bool = False,
    ignore_void: bool = False,
    ignore_red_note: bool = False,
) -> dict[str, Any] | None:
    paper, rot = detect_and_upright(raw_img, ocr, skip_rotated=skip_rotated)
    if paper is None:
        return None

    pw, ph = paper.size
    black = extract_black_channel(paper)
    lines = find_text_lines(black, ink_thresh=150, min_h=14)

    rec_no: str | None = None
    rec_date: str | None = None
    rec_cat: str | None = None
    printed_cents: int | None = None

    categories = ["交通费", "住宿费", "餐饮费", "办公费", "礼品卡"]

    for x0, y0, x1, y1 in lines:
        line_crop = black.crop((x0, y0, x1, y1))
        lw, lh = line_crop.size
        if lh < 16 or lh > 55:
            continue

        # Classify line by prefix template matching
        cands = [
            ("no", "单据号："),
            ("date", "开票日期："),
            ("cat", "费用类别："),
            ("total", "合计金额："),
        ]
        best_key = None
        best_rms = 999.0
        best_pw = 0
        for key, label in cands:
            rms, pw_used = ocr.prefix_rms(line_crop, label)
            if rms < best_rms:
                best_rms = rms
                best_key = key
                best_pw = pw_used

        if best_rms > 78.0 or best_key is None:
            continue

        # Slice value portion after prefix
        val_crop = line_crop.crop((min(lw - 1, best_pw + 2), 0, lw, lh))

        if best_key == "no":
            s = ocr.read_ascii_line(val_crop, "NO.0123456789", ref_chars="NO80")
            m = re.search(r"(\d{6})", s)
            if m:
                rec_no = f"NO.{m.group(1)}"

        elif best_key == "date":
            s = ocr.read_ascii_line(val_crop, "0123456789-", ref_chars="2026-11")
            m = re.search(r"(20\d{2})-?(\d{2})-?(\d{2})", s)
            if m:
                rec_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

        elif best_key == "cat":
            # Tight crop value and match against known category templates
            inv = val_crop.point(lambda v: 255 if v < 165 else 0)
            bb = inv.getbbox()
            if bb:
                vt = val_crop.crop(bb)
                best_cat = min(categories, key=lambda c: ocr.phrase_rms(vt, c))
                rec_cat = best_cat

        elif best_key == "total":
            s = ocr.read_ascii_line(val_crop, "¥0123456789.", ref_chars="¥80.5")
            m = re.search(r"(\d+)\.(\d{2})", s)
            if m:
                printed_cents = int(m.group(1)) * 100 + int(m.group(2))

    # Red-chroma analysis: detect VOID stamp vs red-pen annotation
    red_map = extract_red_map(paper)
    red_bin = red_map.point(lambda v: 255 if v > 52 else 0)
    red_pixels = red_bin.histogram()[255]
    red_bb = red_bin.getbbox()

    is_void = False
    red_actual_cents: int | None = None

    if red_pixels > 500 and red_bb is not None:
        rx0, ry0, rx1, ry1 = red_bb
        rw_r = rx1 - rx0
        rh_r = ry1 - ry0

        # Big diagonal stamp across middle body (starts well above total line, large area/pixels)
        if not ignore_void and ry0 < int(ph * 0.60) and rw_r > 220 and rh_r > 130 and red_pixels > 9000:
            is_void = True
        elif not ignore_red_note and ry0 >= int(ph * 0.60):
            # Red-pen annotation in total band: locate lines via red_map, read crisp glyphs from Green channel
            red_gray_loc = ImageOps.autocontrast(ImageOps.invert(red_map), cutoff=0)
            green_ch = ImageOps.autocontrast(paper.getchannel("G"), cutoff=1)
            # Skip strikethrough line on printed total by starting 28px below top of red bbox
            sub_y0 = min(ph - 10, ry0 + 28)
            red_lower_loc = red_gray_loc.crop((0, sub_y0, pw, ph))
            green_lower = green_ch.crop((0, sub_y0, pw, ph))
            red_lines = find_text_lines(red_lower_loc, ink_thresh=185, min_h=12)
            for lx0, ly0, lx1, ly1 in red_lines:
                rcrop = green_lower.crop((lx0, ly0, lx1, ly1))
                rms, pw_used = ocr.prefix_rms(rcrop, "实付")
                if rms < 68.0:
                    val_r = rcrop.crop((min(rcrop.size[0] - 1, pw_used + 4), 0, rcrop.size[0], rcrop.size[1]))
                    s = ocr.read_ascii_line(
                        val_r,
                        "¥0123456789.",
                        ref_chars="¥80.5",
                        ink_thresh=140,
                        stop_on_wide_gap=True,
                    )
                    m = re.search(r"(\d+)\.(\d{2})", s)
                    if m:
                        red_actual_cents = int(m.group(1)) * 100 + int(m.group(2))
                        break

    return {
        "no": rec_no,
        "date": rec_date,
        "category": rec_cat,
        "printed_cents": printed_cents,
        "red_actual_cents": red_actual_cents,
        "is_void": is_void,
        "rotation": rot,
    }


def parse_finance_rules(workdir: Path) -> tuple[str, set[str]]:
    """Read target year-month and allowed categories from 财务邮件.txt."""
    text = read_text_any(workdir / "财务邮件.txt")
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", text)
    target_ym = f"{int(m.group(1)):04d}-{int(m.group(2)):02d}" if m else "2026-11"
    allowed: set[str] = set()
    for cat in ("交通费", "住宿费", "餐饮费", "办公费"):
        if cat in text:
            allowed.add(cat)
    if not allowed:
        allowed = {"交通费", "住宿费", "餐饮费", "办公费"}
    return target_ym, allowed


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    skip_rotated: bool = False,
    ignore_void: bool = False,
    double_count_dup: bool = False,
    ignore_red_note: bool = False,
    ignore_period_and_cat: bool = False,
) -> None:
    workdir = Path(workdir)
    target_ym, allowed_cats = parse_finance_rules(workdir)
    images = extract_pdf_images(workdir / "报销扫描件.pdf")
    ocr = TemplateOCR()

    parsed: list[dict[str, Any]] = []
    for im in images:
        rec = parse_receipt_page(
            im,
            ocr,
            skip_rotated=skip_rotated,
            ignore_void=ignore_void,
            ignore_red_note=ignore_red_note,
        )
        if rec and rec["no"]:
            parsed.append(rec)

    void_nos: list[str] = []
    red_nos: list[str] = []
    seen_counts: dict[str, int] = {}
    valid_rows: list[dict[str, Any]] = []

    for rec in parsed:
        no = rec["no"]
        seen_counts[no] = seen_counts.get(no, 0) + 1
        if rec["is_void"]:
            if no not in void_nos:
                void_nos.append(no)
            continue

        if rec["red_actual_cents"] is not None:
            if no not in red_nos:
                red_nos.append(no)
            eff_cents = rec["red_actual_cents"]
        else:
            eff_cents = rec["printed_cents"]

        if eff_cents is None:
            continue

        # Check period and category rules
        if not ignore_period_and_cat:
            if not (rec["date"] and rec["date"].startswith(target_ym + "-")):
                continue
            if rec["category"] not in allowed_cats:
                continue

        # Deduplicate repeated scans unless double_count_dup is requested
        if not double_count_dup and seen_counts[no] > 1:
            continue

        valid_rows.append({
            "no": no,
            "date": rec["date"] or "",
            "category": rec["category"] or "",
            "cents": eff_cents,
        })

    dup_nos = [no for no, cnt in seen_counts.items() if cnt > 1]
    valid_rows.sort(key=lambda x: x["no"])
    total_cents = sum(x["cents"] for x in valid_rows)

    csv_lines = ["单据号,日期,类别,有效金额"]
    for row in valid_rows:
        csv_lines.append(f"{row['no']},{row['date']},{row['category']},{row['cents'] / 100:.2f}")
    (workdir / "报销审核.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")

    summary_lines = [
        f"有效单据数：{len(valid_rows)}",
        f"报销总额：{total_cents / 100:.2f}",
        f"作废单据号：{void_nos[0] if void_nos else '无'}",
        f"重复单据号：{dup_nos[0] if dup_nos else '无'}",
        f"核减批注单据号：{red_nos[0] if red_nos else '无'}",
    ]
    (workdir / "审核结论.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
