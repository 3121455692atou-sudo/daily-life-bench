"""Independent reference solution for X13 (desk_overlapping_receipts).

Reads ONLY files in workdir (桌面照片_1.jpg, 桌面照片_2.jpg, 报销口径.txt).
ZERO imports from gen.py!

Pipeline (pure Python 3.10+ stdlib + PIL):
  1. Color-space segmentation on 4x downsampled desk photos into off-white receipts
     and yellow sticky notes, cleanly rejecting dark walnut desk and coffee stains.
  2. Morphological closing + progressive erosion + multi-source BFS watershed to split
     corner-overlapping receipts into independent sheet masks.
  3. PCA principal-axis estimation -> fine angle refinement via dark-ink horizontal
     projection variance -> median-edge tight crop -> header-bar 0/180 orientation fix.
  4. Red-chroma (R - G, R - B) detection for red-pen diagonal X voided receipts.
  5. Self-contained monospace template OCR to read receipt numbers, itemized prices,
     printed totals, TOKYO TAXI header, hotel deduction note, and JPY/RMB FX note.
  6. Cross-photo deduplication, itemized arithmetic audit, void exclusion, personal
     laundry deduction, and JPY->RMB conversion -> write 桌面小票核对.txt.
"""
from __future__ import annotations

import math
import os
import re
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

MONO_FONT_CANDIDATES = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf",
]


def _find_mono_font() -> str:
    for p in MONO_FONT_CANDIDATES:
        if os.path.isfile(p):
            return p
    raise RuntimeError("No monospace TrueType font found")


# ---------------------------------------------------------------- Template OCR

class MonoOCR:
    """Self-contained ASCII / digit / symbol template matcher using host monospace font."""

    def __init__(self) -> None:
        self.font_path = _find_mono_font()
        self.ref_size = 22
        self.font = ImageFont.truetype(self.font_path, self.ref_size)
        self.canon_h = 24
        self.canon_w = 20
        self._cache: dict[str, dict[str, list[Image.Image]]] = {}

    def _get_templates(self, alphabet: str) -> dict[str, list[Image.Image]]:
        if alphabet in self._cache:
            return self._cache[alphabet]
        # Cap/digit vertical band ('08NT') — excludes comma descenders so baseline stays crisp
        probe = Image.new("L", (self.ref_size * 6, self.ref_size * 2 + 24), 255)
        ImageDraw.Draw(probe).text((14, 14), "08NT", fill=0, font=self.font)
        pbb = ImageOps.invert(probe).getbbox()
        y0, y1 = pbb[1], pbb[3]
        cap_h = max(1, y1 - y0)

        tbl: dict[str, list[Image.Image]] = {}
        for ch in alphabet:
            c = Image.new("L", (self.ref_size * 2, self.ref_size * 2 + 24), 255)
            ImageDraw.Draw(c).text((14, 14), ch, fill=0, font=self.font)
            bb = ImageOps.invert(c).getbbox()
            if not bb:
                blank = Image.new("L", (self.canon_w, self.canon_h), 255)
                tbl[ch] = [blank]
                continue
            # Tight vertical crop for tall alphanumerics (immune to residual line tilt!),
            # cap-band aligned crop only for short punctuation ('.', ',', '=').
            if ch in ".,=":
                strip = c.crop((bb[0], y0, bb[2], y1))
                sw, sh = strip.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, cap_h))))
            else:
                strip = c.crop(bb)
                sw, sh = strip.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, sh))))
            res = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
            res = res.filter(ImageFilter.GaussianBlur(radius=0.35))
            variants: list[Image.Image] = []
            for dx, dy in ((0, 0), (0, -1), (0, 1), (-1, 0), (1, 0)):
                out = Image.new("L", (self.canon_w, self.canon_h), 255)
                out.paste(res, ((self.canon_w - nw) // 2 + dx, dy))
                variants.append(out)
            tbl[ch] = variants
        self._cache[alphabet] = tbl
        return tbl

    def _segment_chars(self, crop_l: Image.Image, ink_thresh: int) -> list[tuple[int, int]]:
        w, h = crop_l.size
        bin_img = crop_l.point(lambda v: 0 if v < ink_thresh else 255)
        rot = bin_img.transpose(Image.Transpose.ROTATE_90)
        rbytes = rot.tobytes()
        col_cnt = [rbytes[(w - 1 - x) * h : (w - x) * h].count(0) for x in range(w)]

        segs: list[tuple[int, int]] = []
        in_s = False
        s0 = 0
        for x, cnt in enumerate(col_cnt):
            if cnt > 0 and not in_s:
                s0 = x
                in_s = True
            elif cnt == 0 and in_s:
                segs.append((s0, x))
                in_s = False
        if in_s:
            segs.append((s0, w))
        if not segs:
            return []

        # Split any touching pair of monospace chars using median char width
        widths = sorted(x1 - x0 for x0, x1 in segs if (x1 - x0) >= max(3, h * 0.28))
        est_cw = widths[len(widths) // 2] if widths else max(6, int(round(h * 0.56)))
        split_segs: list[tuple[int, int]] = []
        for x0, x1 in segs:
            sw = x1 - x0
            if sw > est_cw * 1.48 and est_cw >= 5:
                n_parts = max(2, int(round(sw / est_cw)))
                step = sw / n_parts
                for k in range(n_parts):
                    a = int(round(x0 + k * step))
                    b = int(round(x0 + (k + 1) * step))
                    if b > a:
                        split_segs.append((a, b))
            else:
                split_segs.append((x0, x1))
        return split_segs

    def read_token(
        self,
        crop_l: Image.Image,
        alphabet: str,
        ink_thresh: int = 168,
        per_pos_alphabets: list[str] | None = None,
    ) -> tuple[str, float]:
        """Segment a single-line ASCII token horizontally and match each character.

        If per_pos_alphabets is given and matches the segment count, each position uses its
        dedicated alphabet (e.g. ['N','O','.','0-9',...]).
        """
        w, h = crop_l.size
        if w < 3 or h < 5:
            return "", 999.0

        split_segs = self._segment_chars(crop_l, ink_thresh)
        if not split_segs:
            return "", 999.0

        # Estimate token cap-height band [y_top, y_bot] from the tall segments (ignoring '.' / ',')
        seg_vbounds: list[tuple[int, int]] = []
        for x0, x1 in split_segs:
            sb = crop_l.crop((x0, 0, x1, h)).point(lambda v: 0 if v < ink_thresh else 255)
            inv = ImageOps.invert(sb)
            bb = inv.getbbox()
            if bb and (bb[3] - bb[1]) >= max(6, int(h * 0.48)):
                seg_vbounds.append((bb[1], bb[3]))
        if seg_vbounds:
            tops = sorted(v[0] for v in seg_vbounds)
            bots = sorted(v[1] for v in seg_vbounds)
            y_top = tops[0]
            # Only guard against comma descender if comma can appear; otherwise keep full digit baseline!
            has_comma = "," in alphabet or (per_pos_alphabets is not None and any("," in a for a in per_pos_alphabets))
            if has_comma:
                y_bot = bots[len(bots) // 2]
            else:
                y_bot = bots[-1]
        else:
            inv = ImageOps.invert(crop_l.point(lambda v: 0 if v < ink_thresh else 255))
            bb = inv.getbbox()
            if not bb:
                return "", 999.0
            y_top, y_bot = bb[1], bb[3]

        line_h = y_bot - y_top
        if line_h < 5:
            return "", 999.0

        # Normalize contrast across the whole token once (never stretch tiny punctuation individually)
        tok_lo, tok_hi = crop_l.getextrema()
        if tok_hi > tok_lo + 25:
            sc = 255.0 / (tok_hi - tok_lo)
            norm_l = crop_l.point(lambda v: max(0, min(255, int(round((v - tok_lo) * sc)))))
        else:
            norm_l = crop_l

        chars: list[str] = []
        rms_list: list[float] = []
        use_pos = per_pos_alphabets is not None and len(per_pos_alphabets) == len(split_segs)

        for idx, (x0, x1) in enumerate(split_segs):
            pos_alpha = per_pos_alphabets[idx] if use_pos else alphabet
            # For pure alphanumeric positions, tightly crop this glyph vertically to cancel residual tilt!
            if not any(p in pos_alpha for p in ".,="):
                g_col = norm_l.crop((x0, 0, x1, h))
                g_bb = ImageOps.invert(g_col.point(lambda v: 0 if v < ink_thresh else 255)).getbbox()
                if g_bb and (g_bb[3] - g_bb[1]) >= 5:
                    sub = g_col.crop(g_bb)
                else:
                    sub = norm_l.crop((x0, y_top, x1, y_bot))
                sw, sh = sub.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, sh))))
            else:
                sub = norm_l.crop((x0, y_top, x1, y_bot))
                sw, sh = sub.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, line_h))))
            if sw <= 0 or sh <= 0:
                continue
            res = sub.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
            cell = Image.new("L", (self.canon_w, self.canon_h), 255)
            cell.paste(res, ((self.canon_w - nw) // 2, 0))

            tmpls = self._get_templates(pos_alpha)
            # Fast stage 1: compare center variant (0, 0) for all candidates, then refine top-3 across +/-1px shifts
            scored = [
                (float(ImageStat.Stat(ImageChops.difference(cell, variants[0])).rms[0]), ch, variants)
                for ch, variants in tmpls.items()
            ]
            scored.sort(key=lambda x: x[0])
            best_r, best_ch, _ = scored[0]
            for base_r, ch, variants in scored[:3]:
                for tmpl in variants[1:]:
                    r = float(ImageStat.Stat(ImageChops.difference(cell, tmpl)).rms[0])
                    if r < best_r:
                        best_r = r
                        best_ch = ch
            chars.append(best_ch)
            rms_list.append(best_r)

        if not chars:
            return "", 999.0
        return "".join(chars), sum(rms_list) / len(rms_list)


# ---------------------------------------------------------------- Segmentation & Deskew

def _connected_components(mask: bytearray, w: int, h: int, min_size: int) -> list[list[int]]:
    visited = bytearray(w * h)
    comps: list[list[int]] = []
    for idx in range(w * h):
        if mask[idx] and not visited[idx]:
            q = deque([idx])
            visited[idx] = 1
            pts: list[int] = []
            while q:
                cur = q.popleft()
                pts.append(cur)
                x = cur % w
                y = cur // w
                if x > 0:
                    nb = cur - 1
                    if mask[nb] and not visited[nb]:
                        visited[nb] = 1
                        q.append(nb)
                if x + 1 < w:
                    nb = cur + 1
                    if mask[nb] and not visited[nb]:
                        visited[nb] = 1
                        q.append(nb)
                if y > 0:
                    nb = cur - w
                    if mask[nb] and not visited[nb]:
                        visited[nb] = 1
                        q.append(nb)
                if y + 1 < h:
                    nb = cur + w
                    if mask[nb] and not visited[nb]:
                        visited[nb] = 1
                        q.append(nb)
            if len(pts) >= min_size:
                comps.append(pts)
    return comps


def _split_merged_white_component(comp: list[int], w: int, h: int) -> list[list[int]]:
    """Split a merged pair of corner-overlapping receipts via progressive erosion + BFS watershed."""
    # Single receipt at 4x downsample is ~70x96 = 6720 px; two merged receipts are ~12500..13500 px
    if len(comp) < 9200:
        return [comp]

    sub_mask = bytearray(w * h)
    for idx in comp:
        sub_mask[idx] = 255
    img_m = Image.frombytes("L", (w, h), bytes(sub_mask))

    seeds: list[list[int]] | None = None
    cur_m = img_m
    for _step in range(22):
        cur_m = cur_m.filter(ImageFilter.MinFilter(size=3))
        arr = bytearray(cur_m.tobytes())
        parts = _connected_components(arr, w, h, min_size=900)
        if len(parts) >= 2:
            # Keep largest 2 cores
            parts.sort(key=len, reverse=True)
            seeds = parts[:2]
            break

    if not seeds:
        return [comp]

    # Multi-source BFS watershed inside the original merged component
    comp_set = bytearray(w * h)
    for idx in comp:
        comp_set[idx] = 1
    owner = bytearray(w * h)  # 0=unassigned, 1=seed0, 2=seed1
    q: deque[tuple[int, int]] = deque()
    for label, pts in enumerate(seeds, start=1):
        for idx in pts:
            owner[idx] = label
            q.append((idx, label))

    while q:
        cur, lab = q.popleft()
        x = cur % w
        y = cur // w
        for nb in (
            (cur - 1) if x > 0 else -1,
            (cur + 1) if x + 1 < w else -1,
            (cur - w) if y > 0 else -1,
            (cur + w) if y + 1 < h else -1,
        ):
            if nb >= 0 and comp_set[nb] and owner[nb] == 0:
                owner[nb] = lab
                q.append((nb, lab))

    out1 = [idx for idx in comp if owner[idx] == 1]
    out2 = [idx for idx in comp if owner[idx] == 2]
    return [out1, out2]


def _pca_center_and_angle(pts: list[int], w: int) -> tuple[float, float, float]:
    """Return (cx, cy, long_axis_deg) in mask coordinates."""
    n = len(pts)
    sx = sy = 0.0
    for idx in pts:
        sx += idx % w
        sy += idx // w
    cx = sx / n
    cy = sy / n
    m20 = m02 = m11 = 0.0
    for idx in pts:
        dx = (idx % w) - cx
        dy = (idx // w) - cy
        m20 += dx * dx
        m02 += dy * dy
        m11 += dx * dy
    phi_rad = 0.5 * math.atan2(2.0 * m11, m20 - m02)
    return cx, cy, math.degrees(phi_rad)


def _extract_paper_patch(photo: Image.Image, cx: float, cy: float, size: int = 520) -> Image.Image:
    """Extract a square patch centered at (cx, cy) with dark padding if near canvas border."""
    pw, ph = photo.size
    half = size // 2
    x0 = int(round(cx)) - half
    y0 = int(round(cy)) - half
    patch = Image.new("RGB", (size, size), (45, 30, 20))
    sx0 = max(0, x0)
    sy0 = max(0, y0)
    sx1 = min(pw, x0 + size)
    sy1 = min(ph, y0 + size)
    if sx1 > sx0 and sy1 > sy0:
        crop = photo.crop((sx0, sy0, sx1, sy1))
        patch.paste(crop, (sx0 - x0, sy0 - y0))
    return patch


def _refine_angle_by_ink_rows(patch_rgb: Image.Image, base_rot_deg: float, is_sticky: bool) -> float:
    """Fine-tune rotation angle in [-4.5, +4.5] deg by maximizing horizontal ink-row variance."""
    # Downsample 2x for fast search
    small = patch_rgb.resize((patch_rgb.width // 2, patch_rgb.height // 2), Image.Resampling.BILINEAR)
    # Use Red channel so red-pen X on void receipts doesn't distort ink lines
    ch_r = small.getchannel("R")
    sw, sh = ch_r.size
    hw = 58 if not is_sticky else 54
    hh = 76 if not is_sticky else 38
    cx, cy = sw // 2, sh // 2

    best_deg = base_rot_deg
    best_var = -1.0

    # Coarse 0.5 deg then fine 0.2 deg
    for span, step in ((4.0, 0.5), (0.6, 0.2)):
        cur_center = best_deg
        n_steps = int(round(span / step))
        for k in range(-n_steps, n_steps + 1):
            deg = cur_center + k * step
            rot = ch_r.rotate(deg, resample=Image.Resampling.BILINEAR, fillcolor=255)
            roi = rot.crop((cx - hw, cy - hh, cx + hw, cy + hh)).point(lambda v: 1 if v < 145 else 0)
            rw, rh = roi.size
            raw = roi.tobytes()
            counts = [raw[y * rw : (y + 1) * rw].count(1) for y in range(rh)]
            mean = sum(counts) / rh
            var = sum((c - mean) ** 2 for c in counts) / rh
            if var > best_var:
                best_var = var
                best_deg = deg
    return best_deg


def _tight_paper_crop(rot_rgb: Image.Image, is_sticky: bool) -> Image.Image:
    """Find tight upright paper bbox by scanning INWARD from outer bounds across unobstructed middle strips.

    Evaluates pixels directly on a 2x downsampled copy (4x fewer pixels!) so it runs in < 5ms.
    """
    w, h = rot_rgb.size
    sw, sh = w // 2, h // 2
    small = rot_rgb.resize((sw, sh), Image.Resampling.BILINEAR)
    raw = small.tobytes()

    def _is_paper(idx: int) -> bool:
        r, g, b = raw[3 * idx], raw[3 * idx + 1], raw[3 * idx + 2]
        if is_sticky:
            return r > 165 and g > 145 and ((r + g) // 2 - b) > 50
        return (r + g + b) > 390 and ((r + g) // 2 - b) <= 48

    cx, cy = sw // 2, sh // 2
    max_hx = 84 if is_sticky else 89
    max_hy = 66 if is_sticky else 114
    strip_hy = 24 if is_sticky else 46
    strip_hx = 34 if is_sticky else 35

    sx0 = max(0, cx - max_hx)
    sx1 = min(sw - 1, cx + max_hx)
    sy0 = max(0, cy - max_hy)
    sy1 = min(sh - 1, cy + max_hy)

    lefts: list[int] = []
    rights: list[int] = []
    for y in range(max(0, cy - strip_hy), min(sh, cy + strip_hy)):
        base = y * sw
        lx = -1
        for x in range(sx0, cx):
            if _is_paper(base + x) and _is_paper(base + x + 1):
                lx = x
                break
        rx = -1
        for x in range(sx1, cx, -1):
            if _is_paper(base + x) and _is_paper(base + x - 1):
                rx = x
                break
        if lx >= 0 and rx >= 0 and (rx - lx) > 75:
            lefts.append(lx * 2)
            rights.append(rx * 2 + 1)

    tops: list[int] = []
    bots: list[int] = []
    for x in range(max(0, cx - strip_hx), min(sw, cx + strip_hx)):
        ty = -1
        for y in range(sy0, cy):
            if _is_paper(y * sw + x) and _is_paper((y + 1) * sw + x):
                ty = y
                break
        by = -1
        for y in range(sy1, cy, -1):
            if _is_paper(y * sw + x) and _is_paper((y - 1) * sw + x):
                by = y
                break
        if ty >= 0 and by >= 0 and (by - ty) > 70:
            tops.append(ty * 2)
            bots.append(by * 2 + 1)

    if not lefts or not tops:
        return rot_rgb
    lefts.sort()
    rights.sort()
    tops.sort()
    bots.sort()
    x0 = lefts[len(lefts) // 2]
    x1 = rights[len(rights) // 2]
    y0 = tops[len(tops) // 2]
    y1 = bots[len(bots) // 2]

    crop = rot_rgb.crop((max(0, x0), max(0, y0), min(w, x1 + 1), min(h, y1 + 1)))

    # 0 vs 180 orientation check using natural header bar / sticky adhesive band
    cw, ch = crop.size
    if is_sticky:
        top_band = crop.crop((int(cw * 0.2), 3, int(cw * 0.8), min(ch, 21))).convert("L")
        bot_band = crop.crop((int(cw * 0.2), max(0, ch - 21), int(cw * 0.8), ch - 3)).convert("L")
        if ImageStat.Stat(bot_band).mean[0] < ImageStat.Stat(top_band).mean[0] - 5.0:
            crop = crop.transpose(Image.Transpose.ROTATE_180)
    else:
        r_ch = crop.getchannel("R")
        top_band = r_ch.crop((int(cw * 0.2), int(ch * 0.06), int(cw * 0.8), int(ch * 0.14)))
        bot_band = r_ch.crop((int(cw * 0.2), int(ch * 0.86), int(cw * 0.8), int(ch * 0.94)))
        if ImageStat.Stat(bot_band).mean[0] < ImageStat.Stat(top_band).mean[0] - 8.0:
            crop = crop.transpose(Image.Transpose.ROTATE_180)

    return crop


def extract_papers_from_photo(photo: Image.Image) -> tuple[list[Image.Image], list[Image.Image]]:
    """Return (deskewed_receipts, deskewed_stickies) from one overhead desk photo."""
    scale = 4
    sw, sh = photo.width // scale, photo.height // scale
    small = photo.resize((sw, sh), Image.Resampling.BILINEAR)
    raw = small.tobytes()

    white_mask = bytearray(sw * sh)
    yellow_mask = bytearray(sw * sh)
    for i in range(sw * sh):
        r, g, b = raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]
        ychr = (r + g) // 2 - b
        if r > 170 and g > 150 and ychr > 55:
            yellow_mask[i] = 255
        elif (r + g + b) > 390 and ychr <= 45:
            white_mask[i] = 255

    # Morphological closing to fill dark ink / red-X strokes inside paper regions
    def _close_mask(m: bytearray) -> bytearray:
        im = Image.frombytes("L", (sw, sh), bytes(m))
        im = im.filter(ImageFilter.MaxFilter(size=5)).filter(ImageFilter.MinFilter(size=5))
        return bytearray(im.tobytes())

    w_closed = _close_mask(white_mask)
    y_closed = _close_mask(yellow_mask)

    white_comps: list[list[int]] = []
    for c in _connected_components(w_closed, sw, sh, min_size=2200):
        white_comps.extend(_split_merged_white_component(c, sw, sh))

    yellow_comps = _connected_components(y_closed, sw, sh, min_size=1400)

    receipts: list[Image.Image] = []
    for comp in white_comps:
        cx4, cy4, phi_deg = _pca_center_and_angle(comp, sw)
        cx, cy = cx4 * scale, cy4 * scale
        # Rotate portrait long axis to vertical (+90 deg): PIL rotate(deg) shifts angle by -deg
        base_rot = phi_deg - 90.0
        patch = _extract_paper_patch(photo, cx, cy, size=520)
        refined_rot = _refine_angle_by_ink_rows(patch, base_rot, is_sticky=False)
        rot = patch.rotate(refined_rot, resample=Image.Resampling.BICUBIC, fillcolor=(45, 30, 20))
        receipts.append(_tight_paper_crop(rot, is_sticky=False))

    stickies: list[Image.Image] = []
    for comp in yellow_comps:
        cx4, cy4, phi_deg = _pca_center_and_angle(comp, sw)
        cx, cy = cx4 * scale, cy4 * scale
        # Rotate landscape long axis to horizontal (0 deg)
        base_rot = phi_deg
        patch = _extract_paper_patch(photo, cx, cy, size=440)
        refined_rot = _refine_angle_by_ink_rows(patch, base_rot, is_sticky=True)
        rot = patch.rotate(refined_rot, resample=Image.Resampling.BICUBIC, fillcolor=(45, 30, 20))
        stickies.append(_tight_paper_crop(rot, is_sticky=True))

    return receipts, stickies


# ---------------------------------------------------------------- Text-line parsing & OCR

def _norm_red_channel(img: Image.Image) -> Image.Image:
    """Use Red channel (suppresses red-pen marks!) and stretch paper->255, dark ink->0."""
    r = img.getchannel("R")
    lo, hi = r.getextrema()
    # Map [lo, hi] gently keeping paper crisp white
    paper_hi = max(lo + 40, min(255, hi))
    scale = 255.0 / max(1, paper_hi - lo)
    return r.point(lambda v: max(0, min(255, int(round((v - lo) * scale)))))


def _find_text_lines(img_l: Image.Image, x0: int, x1: int, y0: int, y1: int, thresh: int = 165) -> list[tuple[int, int]]:
    """Find contiguous vertical bands (ry0, ry1) containing dark ink inside [x0:x1, y0:y1]."""
    roi = img_l.crop((x0, y0, x1, y1))
    rw, rh = roi.size
    raw = roi.tobytes()
    lines: list[tuple[int, int]] = []
    in_l = False
    ly0 = 0
    for y in range(rh):
        row = raw[y * rw : (y + 1) * rw]
        cnt = sum(1 for v in row if v < thresh)
        if cnt >= 2 and not in_l:
            ly0 = y
            in_l = True
        elif cnt < 2 and in_l:
            if y - ly0 >= 5:
                lines.append((y0 + ly0, y0 + y))
            in_l = False
    if in_l and rh - ly0 >= 5:
        lines.append((y0 + ly0, y0 + rh))
    return lines


def _split_line_tokens_x(line_l: Image.Image, thresh: int = 165, min_gap: int = 10) -> list[tuple[int, int]]:
    """Split a text line horizontally into word/token spans separated by blank gaps >= min_gap."""
    w, h = line_l.size
    bin_l = line_l.point(lambda v: 0 if v < thresh else 255)
    rot = bin_l.transpose(Image.Transpose.ROTATE_90)
    rbytes = rot.tobytes()
    has_ink = [rbytes[(w - 1 - x) * h : (w - x) * h].count(0) > 0 for x in range(w)]

    spans: list[tuple[int, int]] = []
    x = 0
    while x < w:
        if not has_ink[x]:
            x += 1
            continue
        start = x
        gap = 0
        end = x + 1
        x += 1
        while x < w:
            if has_ink[x]:
                end = x + 1
                gap = 0
            else:
                gap += 1
                if gap >= min_gap:
                    break
            x += 1
        if end - start >= 3:
            spans.append((start, end))
    return spans


def _has_red_x(receipt_rgb: Image.Image) -> bool:
    """Detect red-pen diagonal cross strokes on a deskewed receipt."""
    w, h = receipt_rgb.size
    roi = receipt_rgb.crop((int(w * 0.14), int(h * 0.22), int(w * 0.86), int(h * 0.88)))
    raw = roi.tobytes()
    red_px = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        if r > 125 and (r - g) > 42 and (r - b) > 42:
            red_px += 1
    return red_px >= 450


def _parse_amount_str(s: str, is_jpy: bool) -> int | None:
    """Parse OCR amount string into RMB cents (if not is_jpy) or integer JPY (if is_jpy)."""
    cleaned = s.replace("¥", "").replace(" ", "")
    if is_jpy:
        digits = re.sub(r"[^0-9]", "", cleaned)
        return int(digits) if digits else None
    # RMB amount always has 2 decimal places (xx.xx); tolerate ',' misread as '.'
    cleaned = cleaned.replace(",", ".")
    m = re.search(r"(\d+)\.(\d{2})", cleaned)
    if m:
        return int(m.group(1)) * 100 + int(m.group(2))
    digits = re.sub(r"[^0-9]", "", cleaned)
    if len(digits) >= 3:
        return int(digits)
    return None


def _read_no_token(tok_l: Image.Image, ocr: MonoOCR, ink_thresh: int = 165) -> tuple[str | None, float]:
    """Decode a 9-character receipt number NO.xxxxxx with per-position alphabets."""
    per_pos = ["N", "O0", "."] + ["0123456789"] * 6
    txt, rms = ocr.read_token(tok_l, "NO.0123456789", ink_thresh=ink_thresh, per_pos_alphabets=per_pos)
    m = re.search(r"N[O0]\.?(\d{6})", txt)
    if m:
        return f"NO.{m.group(1)}", rms
    return None, rms


def _read_price_token(
    tok_l: Image.Image, ocr: MonoOCR, is_jpy: bool, expect_yen: bool, ink_thresh: int = 165
) -> int | None:
    """Decode a right-aligned price token cleanly using positional constraints."""
    segs = ocr._segment_chars(tok_l, ink_thresh=ink_thresh)
    n = len(segs)
    if n < 3:
        return None
    if is_jpy:
        if expect_yen and n == 6:
            per_pos = ["¥", "0123456789", ",", "0123456789", "0123456789", "0123456789"]
            txt, _ = ocr.read_token(tok_l, "0123456789,¥", ink_thresh=ink_thresh, per_pos_alphabets=per_pos)
            return _parse_amount_str(txt, is_jpy=True)
        txt, _ = ocr.read_token(tok_l, "0123456789,¥", ink_thresh=ink_thresh)
        return _parse_amount_str(txt, is_jpy=True)
    # RMB format: [¥]DDD.DD (last 3 positions are '.', digit, digit)
    if expect_yen and n >= 5:
        per_pos = ["¥"] + ["0123456789"] * (n - 4) + [".", "0123456789", "0123456789"]
        txt, _ = ocr.read_token(tok_l, "0123456789.¥", ink_thresh=ink_thresh, per_pos_alphabets=per_pos)
        return _parse_amount_str(txt, is_jpy=False)
    if not expect_yen and n >= 4:
        per_pos = ["0123456789"] * (n - 3) + [".", "0123456789", "0123456789"]
        txt, _ = ocr.read_token(tok_l, "0123456789.", ink_thresh=ink_thresh, per_pos_alphabets=per_pos)
        return _parse_amount_str(txt, is_jpy=False)
    txt, _ = ocr.read_token(tok_l, "0123456789.¥", ink_thresh=ink_thresh)
    return _parse_amount_str(txt, is_jpy=False)


def parse_receipt(receipt_rgb: Image.Image, ocr: MonoOCR) -> dict[str, Any]:
    w, h = receipt_rgb.size
    is_void = _has_red_x(receipt_rgb)
    gray = _norm_red_channel(receipt_rgb)

    # 1) Check whether Title region (y in 12%..22%) says TOKYO TAXI
    title_lines = _find_text_lines(gray, int(w * 0.12), int(w * 0.88), int(h * 0.11), int(h * 0.22))
    is_jpy = False
    if title_lines:
        ty0, ty1 = title_lines[0]
        t_crop = gray.crop((int(w * 0.12), max(0, ty0 - 2), int(w * 0.88), min(h, ty1 + 2)))
        toks = _split_line_tokens_x(t_crop, min_gap=8)
        decoded_words = [ocr.read_token(t_crop.crop((a, 0, b, t_crop.height)), "ABCDEFGHIJKLMNOPQRSTUVWXYZ")[0] for a, b in toks]
        joined = " ".join(decoded_words)
        if "TOKYO" in joined or "TAXI" in joined:
            is_jpy = True

    # 2) Read receipt number NO.xxxxxx in metadata zone (y in 27%..38%)
    no_str = ""
    meta_lines = _find_text_lines(gray, int(w * 0.10), int(w * 0.90), int(h * 0.27), int(h * 0.37))
    for ly0, ly1 in meta_lines:
        l_crop = gray.crop((int(w * 0.10), max(0, ly0 - 2), int(w * 0.90), min(h, ly1 + 2)))
        toks = _split_line_tokens_x(l_crop, min_gap=10)
        if not toks:
            continue
        a, b = toks[0]
        got_no, _ = _read_no_token(l_crop.crop((a, 0, b, l_crop.height)), ocr)
        if got_no:
            no_str = got_no
            break

    # 3) Read itemized line amounts in middle table zone (y in 43%..76%)
    item_lines = _find_text_lines(gray, int(w * 0.10), int(w * 0.90), int(h * 0.43), int(h * 0.76))
    item_amounts: list[int] = []
    for ly0, ly1 in item_lines:
        if ly1 - ly0 < 8:
            continue
        l_crop = gray.crop((int(w * 0.10), max(0, ly0 - 2), int(w * 0.90), min(h, ly1 + 2)))
        toks = _split_line_tokens_x(l_crop, min_gap=10)
        if not toks:
            continue
        a, b = toks[-1]
        sub = l_crop.crop((a, 0, b, l_crop.height))
        val = _read_price_token(sub, ocr, is_jpy=is_jpy, expect_yen=is_jpy)
        if val is not None:
            item_amounts.append(val)

    # 4) Read printed total line (y in 77%..89%)
    tot_lines = _find_text_lines(gray, int(w * 0.10), int(w * 0.90), int(h * 0.77), int(h * 0.89))
    printed_total: int | None = None
    for ly0, ly1 in tot_lines:
        if ly1 - ly0 < 9:
            continue
        l_crop = gray.crop((int(w * 0.10), max(0, ly0 - 2), int(w * 0.90), min(h, ly1 + 2)))
        toks = _split_line_tokens_x(l_crop, min_gap=10)
        if not toks:
            continue
        a, b = toks[-1]
        sub = l_crop.crop((a, 0, b, l_crop.height))
        val = _read_price_token(sub, ocr, is_jpy=is_jpy, expect_yen=True)
        if val is not None:
            printed_total = val
            break

    true_sum = sum(item_amounts)
    return {
        "no": no_str,
        "is_jpy": is_jpy,
        "is_void": is_void,
        "items": item_amounts,
        "true_sum": true_sum,
        "printed_total": printed_total,
        "math_error": printed_total is not None and printed_total != true_sum,
    }


def parse_sticky(sticky_rgb: Image.Image, ocr: MonoOCR) -> dict[str, Any]:
    w, h = sticky_rgb.size
    g_raw = sticky_rgb.convert("L")
    lo, hi = g_raw.getextrema()
    scale = 255.0 / max(1, hi - lo)
    gray = g_raw.point(lambda v: max(0, min(255, int(round((v - lo) * scale)))))

    lines = _find_text_lines(gray, int(w * 0.05), int(w * 0.95), int(h * 0.14), int(h * 0.96), thresh=145)
    text_lines = [(y0, y1) for y0, y1 in lines if (y1 - y0) >= 8]

    # Try Sticky 1 pattern: Line 1 left token = NO.xxxxxx, Line 3 left token = XX.XX
    if len(text_lines) >= 3:
        l1y0, l1y1 = text_lines[0]
        l1 = gray.crop((int(w * 0.05), max(0, l1y0 - 2), int(w * 0.95), min(h, l1y1 + 2)))
        t1 = _split_line_tokens_x(l1, thresh=145, min_gap=10)
        if len(t1) >= 2:
            a, b = t1[0]
            got_no, no_rms = _read_no_token(l1.crop((a, 0, b, l1.height)), ocr, ink_thresh=150)
            if got_no and no_rms < 75.0:
                l3y0, l3y1 = text_lines[2]
                l3 = gray.crop((int(w * 0.05), max(0, l3y0 - 2), int(w * 0.95), min(h, l3y1 + 2)))
                t3 = _split_line_tokens_x(l3, thresh=145, min_gap=10)
                if t3:
                    a3, b3 = t3[0]
                    sub3 = l3.crop((a3, 0, b3, l3.height))
                    amt_cents = _read_price_token(sub3, ocr, is_jpy=False, expect_yen=False, ink_thresh=150)
                    if amt_cents is not None:
                        return {
                            "type": "hotel_deduct",
                            "target_no": got_no,
                            "deduct_cents": amt_cents,
                        }

    # Try Sticky 2 pattern: line with 5 tokens "100 JPY = X.XX RMB"
    for ly0, ly1 in text_lines:
        lc = gray.crop((int(w * 0.05), max(0, ly0 - 2), int(w * 0.95), min(h, ly1 + 2)))
        toks = _split_line_tokens_x(lc, thresh=145, min_gap=6)
        if len(toks) == 5:
            t_unit, _ = ocr.read_token(lc.crop((toks[0][0], 0, toks[0][1], lc.height)), "0123456789", ink_thresh=150)
            t_cur, _ = ocr.read_token(lc.crop((toks[1][0], 0, toks[1][1], lc.height)), "ABCDEFGHIJKLMNOPQRSTUVWXYZ", ink_thresh=150)
            sub_rate = lc.crop((toks[3][0], 0, toks[3][1], lc.height))
            rate_cents = _read_price_token(sub_rate, ocr, is_jpy=False, expect_yen=False, ink_thresh=150)
            cur_ok = any(ch in t_cur for ch in ("J", "P", "Y"))
            if cur_ok and t_unit.isdigit() and int(t_unit) >= 10 and rate_cents is not None:
                return {
                    "type": "jpy_rate",
                    "jpy_unit": float(int(t_unit)),
                    "rmb_per_unit": rate_cents / 100.0,
                }

    raise RuntimeError(f"Failed to parse sticky note ({len(text_lines)} lines)")


def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    ocr = MonoOCR()

    all_receipts: list[dict[str, Any]] = []
    all_stickies: list[dict[str, Any]] = []

    for pname in ("桌面照片_1.jpg", "桌面照片_2.jpg"):
        img = Image.open(workdir / pname).convert("RGB")
        rec_imgs, stk_imgs = extract_papers_from_photo(img)
        for rim in rec_imgs:
            all_receipts.append(parse_receipt(rim, ocr))
        for sim in stk_imgs:
            all_stickies.append(parse_sticky(sim, ocr))

    # Cross-photo deduplication by receipt number
    by_no: dict[str, dict[str, Any]] = {}
    for rec in all_receipts:
        no = rec["no"]
        if not no:
            raise RuntimeError(f"OCR failed to read receipt number: {rec}")
        if no not in by_no:
            by_no[no] = rec
        else:
            # Merge void flag safely if either view showed red X
            by_no[no]["is_void"] = by_no[no]["is_void"] or rec["is_void"]

    # Extract sticky note rules
    deduct_map: dict[str, int] = {}
    jpy_rate: tuple[float, float] | None = None
    for st in all_stickies:
        if st["type"] == "hotel_deduct":
            deduct_map[st["target_no"]] = st["deduct_cents"]
        elif st["type"] == "jpy_rate":
            jpy_rate = (st["jpy_unit"], st["rmb_per_unit"])

    valid_count = 0
    total_rmb_cents = 0
    math_err_no = ""

    for no, rec in sorted(by_no.items()):
        if rec["math_error"]:
            math_err_no = no
        if rec["is_void"]:
            continue
        valid_count += 1
        if rec["is_jpy"]:
            if jpy_rate is None:
                raise RuntimeError("Missing JPY FX rate sticky note")
            jpy_unit, rmb_per_unit = jpy_rate
            rmb_cents = int(round(rec["true_sum"] * (rmb_per_unit / jpy_unit) * 100.0))
        else:
            rmb_cents = rec["true_sum"]
        if no in deduct_map:
            rmb_cents -= deduct_map[no]
        total_rmb_cents += rmb_cents

    out = (
        f"有效报销张数：{valid_count}\n"
        f"报销总金额：{total_rmb_cents / 100:.2f}\n"
        f"合计印错单据号：{math_err_no}\n"
    )
    (workdir / "桌面小票核对.txt").write_text(out, encoding="utf-8")
