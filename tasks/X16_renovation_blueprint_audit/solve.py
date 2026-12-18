"""Independent reference solution for X16 (renovation_blueprint_audit).

Reads ONLY the 4 files in workdir:
  - 水电与户型施工图.png
  - 现场变更拍屏.jpg
  - 业主施工群.txt
  - 工长增项报价单.xlsx
ZERO imports from gen.py or build.py!

Pure Python 3.10+ stdlib + PIL.
"""
from __future__ import annotations

import math
import os
import re
import zipfile
from collections import deque
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

RESAMPLE_BICUBIC = getattr(Image, "Resampling", Image).BICUBIC
RESAMPLE_BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
TRANSFORM_PERSPECTIVE = getattr(Image, "Transform", Image).PERSPECTIVE
ROTATE_90 = getattr(Image, "Transpose", Image).ROTATE_90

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

SYM_TYPES = [
    "五孔插座",
    "16A空调插座",
    "防溅插座",
    "单控开关",
    "双控开关",
]

SYM_CALLOUTS = {
    "五孔插座": "+五孔",
    "16A空调插座": "+16A",
    "防溅插座": "+防溅",
    "单控开关": "+单控",
    "双控开关": "+双控",
}

ROOMS = ["主卧", "次卧", "客厅", "厨房", "卫生间", "阳台"]


def _find_font(candidates: list[str]) -> str:
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise RuntimeError(f"No suitable font found in {candidates[:3]}")


# ---------------------------------------------------------------- 1. Parse XLSX (stdlib)

def _col_to_idx(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def _parse_quote_xlsx(path: Path) -> dict[str, Any]:
    ns_m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    ns_r = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

    with zipfile.ZipFile(path, "r") as z:
        names = set(z.namelist())
        sst: list[str] = []
        sst_path = next((n for n in names if n.lower() == "xl/sharedstrings.xml"), None)
        if sst_path:
            root_sst = ET.fromstring(z.read(sst_path))
            for si in root_sst.findall(f"{ns_m}si"):
                sst.append("".join(t.text or "" for t in si.iter(f"{ns_m}t")))

        # Locate first sheet via workbook.xml
        sheet_target = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            wb_root = ET.fromstring(z.read("xl/workbook.xml"))
            rels_root = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            rel_map = {}
            for rel in rels_root:
                tgt = rel.get("Target", "")
                rel_map[rel.get("Id")] = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
            sh_el = wb_root.find(f"{ns_m}sheets/{ns_m}sheet")
            if sh_el is not None:
                rid = sh_el.get(f"{ns_r}id")
                if rid in rel_map and rel_map[rid] in names:
                    sheet_target = rel_map[rid]

        sh_root = ET.fromstring(z.read(sheet_target))
        rows_map: dict[int, dict[int, Any]] = {}
        for row_el in sh_root.iter(f"{ns_m}row"):
            r_num = int(row_el.get("r", "0"))
            row_dict = rows_map.setdefault(r_num, {})
            for c_el in row_el.findall(f"{ns_m}c"):
                ref = c_el.get("r", "")
                m = re.match(r"([A-Za-z]+)(\d+)", ref)
                if not m:
                    continue
                c_idx = _col_to_idx(m.group(1))
                t = c_el.get("t", "n")
                ve = c_el.find(f"{ns_m}v")
                raw = ve.text if ve is not None else None
                if t == "s":
                    val = sst[int(raw)] if raw is not None else None
                elif t == "inlineStr":
                    ise = c_el.find(f"{ns_m}is")
                    val = "".join(x.text or "" for x in ise.iter(f"{ns_m}t")) if ise is not None else ""
                elif t in ("str", "b", "e", "d"):
                    val = raw
                else:
                    val = float(raw) if raw not in (None, "") else None
                row_dict[c_idx] = val

    # Find header row
    hdr_row = None
    col_name = 2
    col_price = 4
    col_qty = 5
    col_sub = 6
    for r_num in sorted(rows_map):
        rd = rows_map[r_num]
        vals = {c: str(v or "").strip() for c, v in rd.items()}
        if any("项目名称" in v for v in vals.values()):
            hdr_row = r_num
            for c, v in vals.items():
                if "项目名称" in v:
                    col_name = c
                elif "单价" in v:
                    col_price = c
                elif "报量" in v or "数量" in v:
                    col_qty = c
                elif "小计" in v or "金额" in v:
                    col_sub = c
            break
    if hdr_row is None:
        raise ValueError("Cannot locate header row in quote xlsx")

    unit_prices: dict[str, float] = {}
    extra_items: list[dict[str, Any]] = []
    foreman_claimed_total = 0.0

    for r_num in sorted(rows_map):
        if r_num <= hdr_row:
            continue
        rd = rows_map[r_num]
        c1 = str(rd.get(1, "") or "").strip()
        name = str(rd.get(col_name, "") or "").strip()
        price = rd.get(col_price)
        qty = rd.get(col_qty)
        sub = rd.get(col_sub)

        if "合计" in c1 or "合计" in name or "总金额" in name:
            if isinstance(sub, (int, float)):
                foreman_claimed_total = float(sub)
            continue

        if not name or not isinstance(price, (int, float)):
            continue

        matched_sym = None
        for st in SYM_TYPES:
            if st in name:
                matched_sym = st
                break
        if matched_sym is not None:
            unit_prices[matched_sym] = float(price)
        elif "蓝色" in name or "插座回路" in name or "布线" in name:
            unit_prices["wire"] = float(price)
        elif "乳胶漆" in name:
            unit_prices["paint"] = float(price)
        else:
            extra_items.append({
                "name": name,
                "price": float(price),
                "qty": float(qty) if isinstance(qty, (int, float)) else 1.0,
                "subtotal": float(sub) if isinstance(sub, (int, float)) else float(price),
            })

    return {
        "unit_prices": unit_prices,
        "extra_items": extra_items,
        "foreman_claimed_total": foreman_claimed_total,
    }


# ---------------------------------------------------------------- 2. Parse Chat Log

def _parse_chat_log(path: Path, extra_items: list[dict[str, Any]]) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    # 1) Chat-canceled red-pen addition: (room, sym_type)
    room_pat = "|".join(ROOMS)
    sym_pat = "|".join(re.escape(s) for s in SYM_TYPES)
    re_cancel = re.compile(
        rf"拍屏里({room_pat})(?:新加的|加的)?(?:那个)?({sym_pat})"
    )
    chat_canceled: list[tuple[str, str]] = []
    for ln in lines:
        if any(k in ln for k in ("不要了", "划掉不装", "不装了", "取消")):
            m = re_cancel.search(ln)
            if m:
                pair = (m.group(1), m.group(2))
                if pair not in chat_canceled:
                    chat_canceled.append(pair)

    # 2) Paint room scope (which rooms are actually painted)
    painted_rooms: list[str] = []
    for ln in lines:
        m = re.search(r"全屋墙面乳胶漆就(?:只)?刷([^，。]+)", ln)
        if m:
            seg = m.group(1)
            painted_rooms = [rm for rm in ROOMS if rm in seg]
    if not painted_rooms:
        # Fallback: parse owner confirmation
        painted_rooms = ["客厅", "主卧", "次卧"]
        for ln in lines:
            if "阳台" in ln and "乳胶漆" in ln:
                if "刷防潮乳胶漆" in ln or "按原方案刷" in ln:
                    if "阳台" not in painted_rooms:
                        painted_rooms.append("阳台")
                elif "不刷乳胶漆" in ln:
                    painted_rooms = [r for r in painted_rooms if r != "阳台"]

    # 3) Check which extra items in Excel are already included in base package
    excluded_extras: set[str] = set()
    for item in extra_items:
        nm = item["name"]
        for ln in lines:
            if nm in ln and any(
                k in ln for k in ("基础半包", "基础包", "不再另收费", "不额外算钱", "自带的工序")
            ):
                excluded_extras.add(nm)
                break

    return {
        "chat_canceled": chat_canceled,
        "painted_rooms": painted_rooms,
        "excluded_extras": excluded_extras,
    }


# ---------------------------------------------------------------- 3. Monospace OCR

class MonoOCR:
    """Self-contained monospace template matcher (pure PIL, zero external OCR)."""

    def __init__(self) -> None:
        self.font_path = _find_font(MONO_FONT_CANDIDATES)
        self.ref_size = 20
        self.font = ImageFont.truetype(self.font_path, self.ref_size)
        self.canon_h = 22
        self.canon_w = 18
        self._cache: dict[str, dict[str, list[bytes]]] = {}

    def _get_templates(self, alphabet: str) -> dict[str, list[bytes]]:
        if alphabet in self._cache:
            return self._cache[alphabet]
        probe = Image.new("L", (self.ref_size * 6, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(probe).text((12, 12), "08CM", fill=0, font=self.font)
        pbb = ImageOps.invert(probe).getbbox()
        y0, y1 = pbb[1], pbb[3]
        cap_h = max(1, y1 - y0)

        tbl: dict[str, list[bytes]] = {}
        for ch in alphabet:
            c = Image.new("L", (self.ref_size * 2, self.ref_size * 2 + 20), 255)
            ImageDraw.Draw(c).text((12, 12), ch, fill=0, font=self.font)
            bb = ImageOps.invert(c).getbbox()
            if not bb:
                tbl[ch] = [bytes([255] * (self.canon_w * self.canon_h))]
                continue
            if ch in ".xm":
                strip = c.crop((bb[0], y0, bb[2], y1))
                sw, sh = strip.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, cap_h))))
            else:
                strip = c.crop(bb)
                sw, sh = strip.size
                nw = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, sh))))
            res = strip.resize((nw, self.canon_h), RESAMPLE_BILINEAR)
            variants: list[bytes] = []
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                out = Image.new("L", (self.canon_w, self.canon_h), 255)
                out.paste(res, ((self.canon_w - nw) // 2 + dx, dy))
                variants.append(out.tobytes())
            tbl[ch] = variants
        self._cache[alphabet] = tbl
        return tbl

    def read_line(self, crop_l: Image.Image, alphabet: str, ink_thresh: int = 185) -> str:
        w, h = crop_l.size
        if w < 3 or h < 4:
            return ""
        bin_img = crop_l.point(lambda v: 0 if v < ink_thresh else 255)
        inv_bb = ImageOps.invert(bin_img).getbbox()
        if not inv_bb:
            return ""
        # Crop tightly vertically to line band
        ly0, ly1 = inv_bb[1], inv_bb[3]
        line_h = max(1, ly1 - ly0)
        line_img = crop_l.crop((inv_bb[0], ly0, inv_bb[2], ly1))
        line_bin = bin_img.crop((inv_bb[0], ly0, inv_bb[2], ly1))

        lw, lh = line_bin.size
        # Segment columns on dark ink, filtering out tall non-text vertical lines (walls/dim lines)
        rot = line_bin.transpose(ROTATE_90)
        rbytes = rot.tobytes()
        col_cnt = [rbytes[(lw - 1 - x) * lh : (lw - x) * lh].count(0) for x in range(lw)]

        raw_segs: list[tuple[int, int]] = []
        in_s = False
        s0 = 0
        for x, cnt in enumerate(col_cnt):
            if cnt > 0 and not in_s:
                s0 = x
                in_s = True
            elif cnt == 0 and in_s:
                raw_segs.append((s0, x))
                in_s = False
        if in_s:
            raw_segs.append((s0, lw))

        # Keep only character-sized segments (reject tall vertical walls/dimension lines & huge symbols/tags)
        char_infos: list[tuple[int, int, tuple[int, int, int, int]]] = []
        for sx0, sx1 in raw_segs:
            seg_bin = line_bin.crop((sx0, 0, sx1, lh))
            sbb = ImageOps.invert(seg_bin).getbbox()
            if not sbb:
                continue
            sw = sbb[2] - sbb[0]
            sh = sbb[3] - sbb[1]
            # Reject vertical lines crossing the crop or oversized non-mono artifacts (room tags, symbols)
            if sh >= 20 or sw >= 18:
                continue
            if sh <= 2 and sw <= 2:
                continue
            char_infos.append((sx0, sx1, sbb))
        if not char_infos:
            return ""

        # Filter to dominant horizontal text baseline (reject stray upper/lower dots or borders)
        cy_list = sorted((info[2][1] + info[2][3]) / 2.0 for info in char_infos)
        med_cy = cy_list[len(cy_list) // 2]
        char_infos = [
            info for info in char_infos
            if abs((info[2][1] + info[2][3]) / 2.0 - med_cy) <= 6.5
        ]
        if not char_infos:
            return ""

        # Compute clean text vertical band [ty0, ty1] from surviving character segments
        ty0 = min(info[2][1] for info in char_infos)
        ty1 = max(info[2][3] for info in char_infos)
        text_h = max(1, ty1 - ty0)

        tbl = self._get_templates(alphabet)
        chars: list[str] = []
        prev_x1: int | None = None
        for sx0, sx1, sbb in char_infos:
            if prev_x1 is not None and (sx0 - prev_x1) > max(4, int(text_h * 0.45)):
                chars.append(" ")
            prev_x1 = sx1
            sh = sbb[3] - sbb[1]
            sw = sbb[2] - sbb[0]
            if sw <= 0 or sh <= 0:
                continue

            # Prepare both full-band (for short chars like '.', 'x', 'm') and tight-crop versions
            band_crop = line_img.crop((sx0 + sbb[0], ty0, sx0 + sbb[2], ty1))
            tight_crop = line_img.crop((sx0 + sbb[0], sbb[1], sx0 + sbb[2], sbb[3]))

            bw_band = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, text_h))))
            im_band = Image.new("L", (self.canon_w, self.canon_h), 255)
            im_band.paste(band_crop.resize((bw_band, self.canon_h), RESAMPLE_BILINEAR),
                          ((self.canon_w - bw_band) // 2, 0))
            b_band = im_band.tobytes()

            bw_tight = max(2, min(self.canon_w - 2, round(sw * self.canon_h / max(1, sh))))
            im_tight = Image.new("L", (self.canon_w, self.canon_h), 255)
            im_tight.paste(tight_crop.resize((bw_tight, self.canon_h), RESAMPLE_BILINEAR),
                           ((self.canon_w - bw_tight) // 2, 0))
            b_tight = im_tight.tobytes()

            # Height ratio helps separate '.' / 'x' / 'm' from tall digits
            h_ratio = sh / max(1.0, float(text_h))
            best_ch = ""
            best_err = 1e18
            for ch, variants in tbl.items():
                if ch == "." and h_ratio > 0.55:
                    continue
                if ch in "0123456789CMTL" and h_ratio < 0.60:
                    continue
                if ch in "xm" and h_ratio > 0.90:
                    continue
                obs = b_band if ch in ".xm" else b_tight
                for tmpl in variants:
                    err = sum(abs(a - b) for a, b in zip(obs, tmpl))
                    if err < best_err:
                        best_err = err
                        best_ch = ch
            chars.append(best_ch)
        return "".join(chars).strip()


# ---------------------------------------------------------------- 4. Image helpers

def _mask_rgb_box(
    r: Image.Image, g: Image.Image, b: Image.Image,
    r_lo: int, r_hi: int, g_lo: int, g_hi: int, b_lo: int, b_hi: int,
) -> Image.Image:
    rm = r.point(lambda v: 255 if r_lo <= v <= r_hi else 0)
    gm = g.point(lambda v: 255 if g_lo <= v <= g_hi else 0)
    bm = b.point(lambda v: 255 if b_lo <= v <= b_hi else 0)
    return ImageChops.darker(ImageChops.darker(rm, gm), bm)


def _neutral_text_gray(crop_rgb: Image.Image) -> Image.Image:
    """Convert RGB crop to grayscale keeping neutral CAD label ink, erasing wires and pure-black symbols."""
    w, h = crop_rgb.size
    data = crop_rgb.tobytes()
    out = bytearray(w * h)
    for i in range(w * h):
        r = data[3 * i]
        g = data[3 * i + 1]
        b = data[3 * i + 2]
        sat = max(r, g, b) - min(r, g, b)
        # Erase saturated wires (blue/red/green) and pure-black electrical symbols (#000000)
        if sat > 55 or (r < 28 and g < 28 and b < 28):
            out[i] = 255
        else:
            out[i] = (r * 77 + g * 150 + b * 29) >> 8
    return Image.frombytes("L", (w, h), bytes(out))


def _row_counts(mask: Image.Image) -> list[int]:
    w, h = mask.size
    raw = mask.tobytes()
    return [raw[y * w : (y + 1) * w].count(255) for y in range(h)]


def _col_counts(mask: Image.Image) -> list[int]:
    w, h = mask.size
    rot = mask.transpose(ROTATE_90)
    raw = rot.tobytes()
    return [raw[(w - 1 - x) * h : (w - x) * h].count(255) for x in range(w)]


def _find_peaks(counts: list[int], thresh: int, merge_gap: int = 8) -> list[int]:
    idxs = [i for i, c in enumerate(counts) if c >= thresh]
    if not idxs:
        return []
    groups: list[list[int]] = [[idxs[0]]]
    for i in idxs[1:]:
        if i - groups[-1][-1] <= merge_gap:
            groups[-1].append(i)
        else:
            groups.append([i])
    centers: list[int] = []
    for grp in groups:
        num = sum(i * counts[i] for i in grp)
        den = sum(counts[i] for i in grp)
        centers.append(int(round(num / max(1, den))))
    return centers


def _connected_components(mask: Image.Image, min_pixels: int = 1) -> list[dict[str, Any]]:
    """Fast 8-connected components on binary L image (0 or 255)."""
    w, h = mask.size
    raw = mask.tobytes()
    visited = bytearray(w * h)
    comps: list[dict[str, Any]] = []

    for y in range(h):
        row_off = y * w
        if 255 not in raw[row_off : row_off + w]:
            continue
        for x in range(w):
            idx = row_off + x
            if raw[idx] == 255 and not visited[idx]:
                q = deque([(x, y)])
                visited[idx] = 1
                cnt = 0
                x0 = x1 = x
                y0 = y1 = y
                sx = sy = 0
                while q:
                    cx, cy = q.popleft()
                    cnt += 1
                    sx += cx
                    sy += cy
                    if cx < x0:
                        x0 = cx
                    if cx > x1:
                        x1 = cx
                    if cy < y0:
                        y0 = cy
                    if cy > y1:
                        y1 = cy
                    for ny in range(max(0, cy - 1), min(h, cy + 2)):
                        noff = ny * w
                        for nx in range(max(0, cx - 1), min(w, cx + 2)):
                            nidx = noff + nx
                            if raw[nidx] == 255 and not visited[nidx]:
                                visited[nidx] = 1
                                q.append((nx, ny))
                if cnt >= min_pixels:
                    comps.append({
                        "count": cnt,
                        "bbox": (x0, y0, x1 + 1, y1 + 1),
                        "cx": sx / cnt,
                        "cy": sy / cnt,
                    })
    return comps


def _extract_runs(arr: list[bool], max_gap: int = 0, min_len: int = 1) -> list[tuple[int, int]]:
    """Return inclusive-exclusive spans (start, end) of True runs bridging gaps <= max_gap."""
    n = len(arr)
    runs: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if arr[i]:
            j = i
            while j < n:
                if arr[j]:
                    j += 1
                else:
                    # Peek ahead for bridgeable gap
                    k = j
                    while k < n and not arr[k] and (k - j) <= max_gap:
                        k += 1
                    if k < n and arr[k] and (k - j) <= max_gap:
                        j = k
                    else:
                        break
            if j - i >= min_len:
                runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


# ---------------------------------------------------------------- 5. Blueprint Parsing

def _parse_blueprint(bp_path: Path, ocr: MonoOCR) -> dict[str, Any]:
    bp = Image.open(bp_path).convert("RGB")
    W, H = bp.size
    R, G, B = bp.split()

    # 1) Find vertical sidebar separator around x = 1150..1550
    border_mask = _mask_rgb_box(R, G, B, 130, 165, 145, 180, 165, 200)
    bc_cols = _col_counts(border_mask.crop((1150, 20, 1550, H - 20)))
    sidebar_x = 1150 + max(range(len(bc_cols)), key=lambda i: bc_cols[i])

    # 2) Measure graphic scale bar (bottom-left: 0 -- 1m -- 2m)
    wall_mask_full = _mask_rgb_box(R, G, B, 35, 75, 45, 85, 60, 100)
    sb_y0, sb_y1 = H - 140, H - 25
    sb_crop = wall_mask_full.crop((20, sb_y0, 520, sb_y1))
    sb_raw = sb_crop.tobytes()
    sb_w, sb_h = sb_crop.size
    solid_rows: list[tuple[int, int, int]] = []
    for y in range(sb_h):
        row = [sb_raw[y * sb_w + x] == 255 for x in range(sb_w)]
        runs = _extract_runs(row, max_gap=0, min_len=60)
        if runs:
            # Leftmost long solid run is the 0..1m dark bar; rightmost dark pixel is the 2m edge
            r0, r1 = runs[0]
            dark_xs = [x for x, v in enumerate(row) if v]
            solid_rows.append((y, r0, dark_xs[-1]))
    if not solid_rows:
        raise ValueError("Cannot locate graphic scale bar")
    mid_y, left_x, right_x = solid_rows[len(solid_rows) // 2]
    # PIL rectangle([sb_x, sb_y, sb_x + 2*ppm, sb_y + sb_h]) has left pixel sb_x and right pixel sb_x + 2*ppm
    ppm = (right_x - left_x) / 2.0

    # 3) Parse Title Block parameters in right sidebar (层高, 普通门高, 推拉门高, 插座立管)
    # Dark text in (sidebar_x + 125, 115, W - 25, 248)
    tb_crop = bp.crop((sidebar_x + 120, 115, W - 25, 248)).convert("L")
    tb_bin = tb_crop.point(lambda v: 255 if v < 175 else 0)
    tb_rc = _row_counts(tb_bin)
    tb_bands = _extract_runs([c > 3 for c in tb_rc], max_gap=2, min_len=6)
    tb_texts = [
        ocr.read_line(tb_crop.crop((0, max(0, y0 - 2), tb_crop.width, min(tb_crop.height, y1 + 2))),
                      "0123456789.m")
        for (y0, y1) in tb_bands[:4]
    ]
    tb_nums = [re.findall(r"\d+(?:\.\d+)?", s) for s in tb_texts]
    if len(tb_nums) < 4 or any(not ns for ns in tb_nums):
        raise ValueError(f"Failed to OCR title block parameters: {tb_texts}")
    h_ceil = int(round(float(tb_nums[0][0])))
    h_door = int(round(float(tb_nums[1][0])))
    h_slide = int(round(float(tb_nums[2][0])))
    vert_drop_m = float(tb_nums[3][0])

    # 4) Detect architectural wall grid lines (px0..px3, py0..py3) in floorplan
    fp_box = (20, 20, sidebar_x - 10, H - 140)
    fp_w = fp_box[2] - fp_box[0]
    fp_h = fp_box[3] - fp_box[1]
    win_mask_full = _mask_rgb_box(R, G, B, 0, 110, 155, 225, 215, 255)
    wall_fp = wall_mask_full.crop(fp_box)
    win_fp = win_mask_full.crop(fp_box)
    wall_plus_win = ImageChops.lighter(wall_fp, win_fp)

    vx = _find_peaks(_col_counts(wall_plus_win), thresh=180, merge_gap=8)
    vy = _find_peaks(_row_counts(wall_plus_win), thresh=180, merge_gap=8)
    vx = [x + fp_box[0] for x in vx]
    vy = [y + fp_box[1] for y in vy]
    if len(vx) != 4 or len(vy) != 4:
        raise ValueError(f"Expected 4x4 wall grid, got vx={vx}, vy={vy}")
    px0, px1, px2, px3 = vx
    py0, py1, py2, py3 = vy

    # Snap room dims to nearest 100mm from wall spans / graphic scale bar (keep exact scale bar ppm!)
    w_left = int(round((px1 - px0) / ppm * 10.0)) * 100
    w_mid = int(round((px2 - px1) / ppm * 10.0)) * 100
    w_right = int(round((px3 - px2) / ppm * 10.0)) * 100
    h_top = int(round((py1 - py0) / ppm * 10.0)) * 100
    h_mid = int(round((py2 - py1) / ppm * 10.0)) * 100
    h_balc = int(round((py3 - py2) / ppm * 10.0)) * 100

    rooms_px = {
        "主卧": (px0, py0, px1, py1),
        "次卧": (px0, py1, px1, py2),
        "客厅": (px1, py0, px2, py2),
        "厨房": (px2, py0, px3, py1),
        "卫生间": (px2, py1, px3, py2),
        "阳台": (px1, py2, px2, py3),
    }
    rooms_mm_size = {
        "主卧": (w_left, h_top),
        "次卧": (w_left, h_mid),
        "客厅": (w_mid, h_top + h_mid),
        "厨房": (w_right, h_top),
        "卫生间": (w_right, h_mid),
        "阳台": (w_mid, h_balc),
    }

    # 5) Detect all exterior windows via sky-blue sill components & OCR their WxH labels
    win_comps = _connected_components(win_fp, min_pixels=20)
    windows: list[dict[str, Any]] = []
    for wc in win_comps:
        bx0, by0, bx1, by1 = wc["bbox"]
        wx0, wy0, wx1, wy1 = bx0 + fp_box[0], by0 + fp_box[1], bx1 + fp_box[0], by1 + fp_box[1]
        is_vert = (wy1 - wy0) > (wx1 - wx0)
        wcx = (wx0 + wx1) / 2.0
        wcy = (wy0 + wy1) / 2.0
        if is_vert:
            if abs(wcx - px0) < 15:
                room = "主卧" if wcy < py1 else "次卧"
                lbl_box = (wx1 + 4, wy0 - 1, wx1 + 126, wy0 + 23)
            else:
                room = "厨房" if wcy < py1 else "卫生间"
                lbl_box = (wx0 - 126, wy1 - 23, wx0 - 4, wy1 + 1)
            geom_w = int(round((wy1 - wy0) / ppm * 10.0)) * 100
        else:
            if abs(wcy - py3) < 15:
                room = "阳台"
            elif wcx < px1:
                room = "次卧"
            elif wcx > px2:
                room = "卫生间"
            else:
                room = "客厅"
            lbl_box = (int(wcx) - 66, wy1 + 4, int(wcx) + 66, wy1 + 28)
            geom_w = int(round((wx1 - wx0) / ppm * 10.0)) * 100

        lbl_gray = _neutral_text_gray(bp.crop(lbl_box))
        lbl_txt = ocr.read_line(lbl_gray, "0123456789x")
        # Drop leading window ID token (e.g. "C1 " -> "01 " or "1 ") before the space
        parts = lbl_txt.split()
        dim_part = parts[-1] if len(parts) >= 2 else lbl_txt
        m = re.search(r"(\d{3,4})\s*x\s*(\d{3,4})", dim_part)
        if not m:
            m = re.search(r"(\d{3,4})\s*x\s*(\d{3,4})", lbl_txt)
        if m:
            win_w = int(round(int(m.group(1)) / 100.0)) * 100
            win_h = int(round(int(m.group(2)) / 100.0)) * 100
            if abs(win_w - geom_w) > 100:
                win_w = geom_w
        else:
            # Fallback if a vertical colored wire sliced the 'x' separator into digit fragments:
            # window width is already known from the sky-blue sill (geom_w), and height is the trailing 3-4 digits!
            win_w = geom_w
            w_len = len(str(geom_w))
            digits_only = re.sub(r"[^0-9]", "", dim_part)
            tail = digits_only[w_len:] if len(digits_only) > w_len + 2 else digits_only
            mh = re.search(r"(1\d{3}|[6-9]\d{2})$", tail)
            if not mh:
                raise ValueError(f"Failed to OCR window label in {room}: {lbl_txt!r} (geom_w={geom_w})")
            win_h = int(round(int(mh.group(1)) / 100.0)) * 100
        windows.append({"room": room, "w": win_w, "h": win_h, "bbox": (wx0, wy0, wx1, wy1)})

    # 6) Detect all doors as wall gaps along every architectural wall segment
    wall_bytes = wall_mask_full.tobytes()
    win_bytes = win_mask_full.tobytes()

    def _has_wall_or_win_h(y: int, x: int) -> bool:
        for dy in range(-3, 4):
            idx = (y + dy) * W + x
            if wall_bytes[idx] == 255 or win_bytes[idx] == 255:
                return True
        return False

    def _has_wall_or_win_v(x: int, y: int) -> bool:
        for dx in range(-3, 4):
            idx = y * W + (x + dx)
            if wall_bytes[idx] == 255 or win_bytes[idx] == 255:
                return True
        return False

    # Define all wall segments and the rooms on their two sides
    wall_segments = [
        # (orient, fixed_coord, start, end, rooms_list)
        ("H", py0, px0, px1, ["主卧"]),
        ("H", py0, px1, px2, ["客厅"]),
        ("H", py0, px2, px3, ["厨房"]),
        ("H", py1, px0, px1, ["主卧", "次卧"]),
        ("H", py1, px2, px3, ["厨房", "卫生间"]),
        ("H", py2, px0, px1, ["次卧"]),
        ("H", py2, px1, px2, ["客厅", "阳台"]),
        ("H", py2, px2, px3, ["卫生间"]),
        ("H", py3, px1, px2, ["阳台"]),
        ("V", px0, py0, py1, ["主卧"]),
        ("V", px0, py1, py2, ["次卧"]),
        ("V", px1, py0, py1, ["主卧", "客厅"]),
        ("V", px1, py1, py2, ["次卧", "客厅"]),
        ("V", px1, py2, py3, ["阳台"]),
        ("V", px2, py0, py1, ["客厅", "厨房"]),
        ("V", px2, py1, py2, ["客厅", "卫生间"]),
        ("V", px2, py2, py3, ["阳台"]),
        ("V", px3, py0, py1, ["厨房"]),
        ("V", px3, py1, py2, ["卫生间"]),
    ]

    doors: list[dict[str, Any]] = []
    # Also detect dark door-track / leaf color (71, 85, 105)
    door_color_mask = _mask_rgb_box(R, G, B, 60, 82, 74, 96, 94, 116)
    dc_bytes = door_color_mask.tobytes()

    for orient, fixed, s0, s1, seg_rooms in wall_segments:
        margin = 10
        if s1 - s0 <= 2 * margin + 40:
            continue
        if orient == "H":
            gaps_arr = [not _has_wall_or_win_h(fixed, x) for x in range(s0 + margin, s1 - margin)]
        else:
            gaps_arr = [not _has_wall_or_win_v(fixed, y) for y in range(s0 + margin, s1 - margin)]
        # Bridge up to 6px where blue/red/green wire crosses through a door opening
        gap_runs = _extract_runs(gaps_arr, max_gap=6, min_len=45)
        for g0, g1 in gap_runs:
            p0 = s0 + margin + g0
            p1 = s0 + margin + g1
            # Wall gap clears [dx0+2, dx1-2] -> cleared span is (dx1 - dx0) - 3 px
            door_w = int(round((p1 - p0 + 3) / ppm * 10.0)) * 100
            # Check if sliding door: has double tracks of door_color (71, 85, 105) right inside gap along wall
            track_hits = 0
            if orient == "H":
                for x in range(p0 + 6, p1 - 6):
                    if dc_bytes[(fixed - 2) * W + x] == 255 or dc_bytes[(fixed + 2) * W + x] == 255:
                        track_hits += 1
            else:
                for y in range(p0 + 6, p1 - 6):
                    if dc_bytes[y * W + (fixed - 2)] == 255 or dc_bytes[y * W + (fixed + 2)] == 255:
                        track_hits += 1
            is_sliding = track_hits >= int((p1 - p0) * 0.45)
            doors.append({
                "rooms": seg_rooms,
                "w": door_w,
                "h": h_slide if is_sliding else h_door,
                "kind": "sliding" if is_sliding else "swing",
            })

    # 7) Extract 5 electrical symbol templates directly from the right sidebar legend!
    max_rgb = ImageChops.lighter(ImageChops.lighter(R, G), B)
    black_full = max_rgb.point(lambda v: 255 if v < 25 else 0)

    leg_box = (sidebar_x + 15, 325, sidebar_x + 95, 635)
    leg_mask = black_full.crop(leg_box)
    leg_rc = _row_counts(leg_mask)
    leg_bands = _extract_runs([c > 0 for c in leg_rc], max_gap=8, min_len=10)
    if len(leg_bands) != 5:
        raise ValueError(f"Expected 5 symbol icons in legend, found {len(leg_bands)}")

    sym_templates: dict[str, dict[str, Any]] = {}
    for st, (by0, by1) in zip(SYM_TYPES, leg_bands):
        band_crop = leg_mask.crop((0, max(0, by0 - 2), leg_mask.width, min(leg_mask.height, by1 + 2)))
        bb = band_crop.getbbox()
        tight = band_crop.crop(bb)
        tw, th = tight.size
        tbytes = tight.tobytes()
        pts = [(x, y) for y in range(th) for x in range(tw) if tbytes[y * tw + x] == 255]

        # Canonical symbol anchor (cx, cy) relative to tight bbox top-left:
        # For switches (solid dot), locate center of densest 5x5 black disk; for sockets, bbox center.
        if "开关" in st:
            best_d = -1
            dot_pts: list[tuple[int, int]] = []
            for y in range(2, th - 2):
                for x in range(2, tw - 2):
                    d = sum(
                        1 for dy in range(-2, 3) for dx in range(-2, 3)
                        if tbytes[(y + dy) * tw + (x + dx)] == 255
                    )
                    if d > best_d:
                        best_d = d
                        dot_pts = [(x, y)]
                    elif d == best_d:
                        dot_pts.append((x, y))
            anchor_x = sum(p[0] for p in dot_pts) / len(dot_pts)
            anchor_y = sum(p[1] for p in dot_pts) / len(dot_pts)
        else:
            anchor_x = (tw - 1) / 2.0
            anchor_y = (th - 1) / 2.0

        sym_templates[st] = {
            "w": tw,
            "h": th,
            "bytes": tbytes,
            "pts": set(pts),
            "anchor": (anchor_x, anchor_y),
        }

    # 8) Detect ALL original electrical symbols in the floorplan via legend template matching
    black_fp = black_full.crop(fp_box)
    # Dilate by radius 3px (7x7) -> bridges <= 6px gaps (merges dashed square + circle of 防溅插座
    # and prongs of 五孔插座) while keeping close neighbor symbols (edge gap >= 8px) separate!
    black_dil = black_fp.filter(ImageFilter.MaxFilter(7))
    sym_comps = _connected_components(black_dil, min_pixels=30)

    def _assign_room(cx: float, cy: float) -> str | None:
        for rm, (rx0, ry0, rx1, ry1) in rooms_px.items():
            if rx0 <= cx <= rx1 and ry0 <= cy <= ry1:
                return rm
        return None

    orig_symbols: list[dict[str, Any]] = []
    for sc_c in sym_comps:
        bx0, by0, bx1, by1 = sc_c["bbox"]
        sub = black_fp.crop((bx0, by0, bx1, by1))
        tbb = sub.getbbox()
        if not tbb:
            continue
        patch = sub.crop(tbb)
        pw, ph = patch.size
        pbytes = patch.tobytes()
        p_pts = {(x, y) for y in range(ph) for x in range(pw) if pbytes[y * pw + x] == 255}

        best_type = None
        best_iou = -1.0
        for st, tmpl in sym_templates.items():
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    shifted = {(x + dx, y + dy) for (x, y) in tmpl["pts"]}
                    inter = len(p_pts & shifted)
                    union = len(p_pts | shifted)
                    iou = inter / max(1, union)
                    if iou > best_iou:
                        best_iou = iou
                        best_type = st

        if best_type is not None and best_iou >= 0.85:
            ax, ay = sym_templates[best_type]["anchor"]
            cx = fp_box[0] + bx0 + tbb[0] + ax
            cy = fp_box[1] + by0 + tbb[1] + ay
            orig_symbols.append({
                "type": best_type,
                "x": cx,
                "y": cy,
                "room": _assign_room(cx, cy),
                "iou": best_iou,
            })
        else:
            # Multi-symbol greedy template peeling fallback if two symbols ever merge
            rem_pts = set(p_pts)
            while len(rem_pts) >= 25:
                m_best = (0.0, None, 0, 0, set())
                for st, tmpl in sym_templates.items():
                    tw, th = tmpl["w"], tmpl["h"]
                    t_pts = tmpl["pts"]
                    for oy_s in range(-1, max(1, ph - th + 2)):
                        for ox_s in range(-1, max(1, pw - tw + 2)):
                            shifted = {(x + ox_s, y + oy_s) for (x, y) in t_pts}
                            inter = len(rem_pts & shifted)
                            if inter < len(t_pts) * 0.80:
                                continue
                            # Check local precision inside template bbox
                            local_obs = {
                                (x, y) for (x, y) in rem_pts
                                if ox_s <= x < ox_s + tw and oy_s <= y < oy_s + th
                            }
                            iou = inter / max(1, len(local_obs | shifted))
                            if iou > m_best[0]:
                                m_best = (iou, st, ox_s, oy_s, shifted)
                if m_best[1] is None or m_best[0] < 0.75:
                    break
                iou_m, st_m, ox_s, oy_s, matched_pts = m_best
                ax, ay = sym_templates[st_m]["anchor"]
                cx = fp_box[0] + bx0 + tbb[0] + ox_s + ax
                cy = fp_box[1] + by0 + tbb[1] + oy_s + ay
                orig_symbols.append({
                    "type": st_m,
                    "x": cx,
                    "y": cy,
                    "room": _assign_room(cx, cy),
                    "iou": iou_m,
                })
                rem_pts -= matched_pts

    # 9) Measure Blue Circuit Wire Length (ordinary socket circuit)
    blue_full = _mask_rgb_box(R, G, B, 0, 85, 50, 145, 180, 255)
    blue_fp = blue_full.crop(fp_box)
    red_fp = _mask_rgb_box(R, G, B, 175, 255, 0, 90, 0, 90).crop(fp_box)
    green_fp = _mask_rgb_box(R, G, B, 0, 80, 120, 210, 30, 120).crop(fp_box)
    cross_fp = ImageChops.lighter(ImageChops.lighter(red_fp, green_fp), black_fp)

    b_raw = blue_fp.tobytes()
    c_raw = cross_fp.tobytes()
    w_raw = wall_fp.tobytes()

    # Detect exact 3px-wide horizontal wire centerlines y_h and vertical centerlines x_v
    horiz_hits = [0] * fp_h
    vert_hits = [0] * fp_w
    for y in range(2, fp_h - 2):
        r_m2 = (y - 2) * fp_w
        r_m1 = (y - 1) * fp_w
        r_0 = y * fp_w
        r_p1 = (y + 1) * fp_w
        r_p2 = (y + 2) * fp_w
        row_slice = b_raw[r_0 : r_0 + fp_w]
        x = row_slice.find(255, 2)
        while x != -1 and x < fp_w - 2:
            if (
                b_raw[r_m1 + x] == 255
                and b_raw[r_p1 + x] == 255
                and b_raw[r_m2 + x] == 0
                and b_raw[r_p2 + x] == 0
            ):
                horiz_hits[y] += 1
            if (
                b_raw[r_0 + x - 1] == 255
                and b_raw[r_0 + x + 1] == 255
                and b_raw[r_0 + x - 2] == 0
                and b_raw[r_0 + x + 2] == 0
            ):
                vert_hits[x] += 1
            x = row_slice.find(255, x + 1)

    h_lines = _find_peaks(horiz_hits, thresh=20, merge_gap=5)
    v_lines = _find_peaks(vert_hits, thresh=18, merge_gap=5)

    # Identify all blue-connected 五孔插座 centers (in fp coordinates)
    blue_sockets_fp: list[tuple[float, float]] = []
    for s in orig_symbols:
        if s["type"] != "五孔插座":
            continue
        sx_f = int(round(s["x"])) - fp_box[0]
        sy_f = int(round(s["y"])) - fp_box[1]
        has_blue = False
        for dy in range(-5, 6):
            for dx in range(-5, 6):
                yy, xx = sy_f + dy, sx_f + dx
                if 0 <= yy < fp_h and 0 <= xx < fp_w and b_raw[yy * fp_w + xx] == 255:
                    has_blue = True
                    break
            if has_blue:
                break
        if has_blue:
            blue_sockets_fp.append((s["x"] - fp_box[0], s["y"] - fp_box[1]))

    # Locate DB (配电箱) bottom port y: the unique vertical blue line whose top blue endpoint
    # does NOT lie on a 五孔插座 or a horizontal blue wire!
    db_port_y: float | None = None
    db_top_y = fp_h
    db_top_x = 0
    for vx_c in v_lines:
        for y in range(fp_h):
            if b_raw[y * fp_w + vx_c] == 255:
                near_sock = any(
                    abs(vx_c - sx) <= 10 and abs(y - sy) <= 12
                    for (sx, sy) in blue_sockets_fp
                )
                near_h = any(abs(y - yh) <= 10 for yh in h_lines)
                if not near_sock and not near_h and y < db_top_y:
                    db_top_y = y
                    db_top_x = vx_c
                break
    if db_top_y < fp_h:
        border_rows: list[int] = []
        for y in range(max(0, db_top_y), min(fp_h, db_top_y + 9)):
            hits = sum(
                1 for xx in range(db_top_x + 6, min(fp_w, db_top_x + 19))
                if w_raw[y * fp_w + xx] == 255
            )
            if hits >= 10:
                border_rows.append(y)
        db_port_y = float(max(border_rows)) if border_rows else float(db_top_y + 3)
    else:
        db_port_y = float(h_lines[0])

    # Candidate snap coordinates
    snap_xs = [float(x) for x in v_lines] + [sx for sx, _ in blue_sockets_fp]
    snap_ys = [float(y) for y in h_lines] + [sy for _, sy in blue_sockets_fp] + [db_port_y]

    def _snap(val: float, cands: list[float], tol: float = 9.0) -> float:
        best = val
        best_d = tol
        for c in cands:
            d = abs(c - val)
            if d < best_d:
                best_d = d
                best = c
        return best

    # Extract maximal horizontal spans along each h_line, bridging crossings & semicircle bridge-hops!
    total_blue_px = 0.0
    for yh in h_lines:
        present = [False] * fp_w
        for x in range(fp_w):
            # Wire pixel on centerline
            if b_raw[yh * fp_w + x] == 255:
                present[x] = True
            else:
                # Check if this x is a bridge-hop (blue arc above yh) or crossing wire right at yh
                is_cross = c_raw[yh * fp_w + x] == 255
                is_hop = any(
                    b_raw[yy * fp_w + x] == 255
                    for yy in range(max(0, yh - 10), max(0, yh - 1))
                )
                if is_cross or is_hop:
                    present[x] = True
        # Require blue pixels directly near endpoints (trim any non-blue cross padding at span ends)
        runs = _extract_runs(present, max_gap=4, min_len=20)
        for x0, x1 in runs:
            # Trim non-blue ends
            while x0 < x1 and b_raw[yh * fp_w + x0] == 0:
                x0 += 1
            while x1 > x0 and b_raw[yh * fp_w + (x1 - 1)] == 0:
                x1 -= 1
            if x1 - x0 < 18:
                continue
            sx0 = _snap(float(x0), snap_xs)
            sx1 = _snap(float(x1 - 1), snap_xs)
            if sx1 > sx0:
                total_blue_px += (sx1 - sx0)

    # Extract maximal vertical spans along each v_line
    for xv in v_lines:
        present = [False] * fp_h
        for y in range(fp_h):
            if b_raw[y * fp_w + xv] == 255:
                present[y] = True
            else:
                is_cross = c_raw[y * fp_w + xv] == 255
                is_hop = any(
                    b_raw[y * fp_w + xx] == 255
                    for xx in range(min(fp_w, xv + 2), min(fp_w, xv + 11))
                )
                if is_cross or is_hop:
                    present[y] = True
        runs = _extract_runs(present, max_gap=4, min_len=20)
        for y0, y1 in runs:
            while y0 < y1 and b_raw[y0 * fp_w + xv] == 0:
                y0 += 1
            while y1 > y0 and b_raw[(y1 - 1) * fp_w + xv] == 0:
                y1 -= 1
            if y1 - y0 < 18:
                continue
            sy0 = _snap(float(y0), snap_ys)
            sy1 = _snap(float(y1 - 1), snap_ys)
            if sy1 > sy0:
                total_blue_px += (sy1 - sy0)

    wire_horiz_m = total_blue_px / ppm
    wire_length_m = wire_horiz_m + len(blue_sockets_fp) * vert_drop_m

    return {
        "bp": bp,
        "sidebar_x": sidebar_x,
        "fp_box": fp_box,
        "ppm": ppm,
        "h_ceil": h_ceil,
        "h_door": h_door,
        "h_slide": h_slide,
        "vert_drop_m": vert_drop_m,
        "rooms_px": rooms_px,
        "rooms_mm_size": rooms_mm_size,
        "doors": doors,
        "windows": windows,
        "orig_symbols": orig_symbols,
        "sym_templates": sym_templates,
        "wire_length_m": wire_length_m,
    }


# ---------------------------------------------------------------- 6. Deskew & Analyze Revision Photo

def _solve_linear(A: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                f = M[r][col]
                if f != 0.0:
                    for j in range(col, n + 1):
                        M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]


def _perspective_coeffs(
    dst_pts: list[tuple[float, float]],
    src_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    A: list[list[float]] = []
    b: list[float] = []
    for (x, y), (u, v) in zip(dst_pts, src_pts):
        A.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y])
        b.append(u)
        A.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y])
        b.append(v)
    return tuple(_solve_linear(A, b))


def _fit_line_robust(pts: list[tuple[float, float]]) -> tuple[float, float]:
    """Fit y = a*x + b with iterative outlier rejection."""
    cur = list(pts)
    a, b = 0.0, 0.0
    for _ in range(4):
        n = len(cur)
        if n < 2:
            break
        sx = sum(p[0] for p in cur)
        sy = sum(p[1] for p in cur)
        sxx = sum(p[0] * p[0] for p in cur)
        sxy = sum(p[0] * p[1] for p in cur)
        den = n * sxx - sx * sx
        if abs(den) < 1e-9:
            break
        a = (n * sxy - sx * sy) / den
        b = (sy - a * sx) / n
        res = [abs(p[1] - (a * p[0] + b)) for p in cur]
        med = sorted(res)[len(res) // 2]
        thr = max(1.5, med * 2.5)
        nxt = [p for p, e in zip(cur, res) if e <= thr]
        if len(nxt) >= max(10, n // 3):
            cur = nxt
    return a, b


def _intersect_hv(a_h: float, b_h: float, a_v: float, b_v: float) -> tuple[float, float]:
    """Intersect y = a_h * x + b_h and x = a_v * y + b_v."""
    # y = a_h * (a_v * y + b_v) + b_h  =>  y * (1 - a_h * a_v) = a_h * b_v + b_h
    y = (a_h * b_v + b_h) / (1.0 - a_h * a_v)
    x = a_v * y + b_v
    return (x, y)


def _deskew_photo_to_blueprint(photo_path: Path, bp_size: tuple[int, int]) -> Image.Image:
    photo = Image.open(photo_path).convert("RGB")
    pw, ph = photo.size
    gray = photo.convert("L")
    # Morphological opening (7x7) removes tiny power LED on bezel while keeping bright screen quad crisp
    scr = gray.point(lambda v: 255 if v > 120 else 0)
    scr = scr.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7))
    raw = scr.tobytes()

    # Scan row edges (left/right) and column edges (top/bottom)
    left_pts: list[tuple[float, float]] = []
    right_pts: list[tuple[float, float]] = []
    for y in range(ph):
        row = raw[y * pw : (y + 1) * pw]
        i0 = row.find(255)
        if i0 == -1:
            continue
        i1 = row.rfind(255)
        if i1 - i0 >= 250:
            left_pts.append((float(i0), float(y)))
            right_pts.append((float(i1), float(y)))

    rot = scr.transpose(ROTATE_90)
    rraw = rot.tobytes()
    top_pts: list[tuple[float, float]] = []
    bot_pts: list[tuple[float, float]] = []
    for x in range(pw):
        col = rraw[(pw - 1 - x) * ph : (pw - x) * ph]
        j0 = col.find(255)
        if j0 == -1:
            continue
        j1 = col.rfind(255)
        if j1 - j0 >= 200:
            top_pts.append((float(x), float(j0)))
            bot_pts.append((float(x), float(j1)))

    # Keep interior 60% of each boundary to avoid rotated corner bevels
    def _mid60(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        k = len(pts)
        return pts[int(k * 0.20) : int(k * 0.80)]

    # Top & Bottom: y = a*x + b; Left & Right: x = a*y + b
    a_top, b_top = _fit_line_robust(_mid60(top_pts))
    a_bot, b_bot = _fit_line_robust(_mid60(bot_pts))
    a_left, b_left = _fit_line_robust([(y, x) for (x, y) in _mid60(left_pts)])
    a_right, b_right = _fit_line_robust([(y, x) for (x, y) in _mid60(right_pts)])

    tl = _intersect_hv(a_top, b_top, a_left, b_left)
    tr = _intersect_hv(a_top, b_top, a_right, b_right)
    br = _intersect_hv(a_bot, b_bot, a_right, b_right)
    bl = _intersect_hv(a_bot, b_bot, a_left, b_left)

    bw, bh = bp_size
    dst_corners = [(0.0, 0.0), (float(bw), 0.0), (float(bw), float(bh)), (0.0, float(bh))]
    src_quad = [tl, tr, br, bl]
    coeffs = _perspective_coeffs(dst_corners, src_quad)
    return photo.transform((bw, bh), TRANSFORM_PERSPECTIVE, coeffs, RESAMPLE_BILINEAR)


def _red_chroma_mask(img: Image.Image, rg_thr: int, rb_thr: int, r_thr: int) -> Image.Image:
    r, g, b = img.split()
    m1 = ImageChops.subtract(r, g).point(lambda v: 255 if v > rg_thr else 0)
    m2 = ImageChops.subtract(r, b).point(lambda v: 255 if v > rb_thr else 0)
    m3 = r.point(lambda v: 255 if v > r_thr else 0)
    return ImageChops.darker(ImageChops.darker(m1, m2), m3)


def _build_callout_templates() -> dict[str, Image.Image]:
    """Render 5 canonical callout text templates (+五孔, +16A, +防溅, +单控, +双控)."""
    fp = _find_font(CN_FONT_CANDIDATES)
    font = ImageFont.truetype(fp, 22)
    tmpls: dict[str, Image.Image] = {}
    for st, lbl in SYM_CALLOUTS.items():
        canvas = Image.new("L", (160, 50), 0)
        ImageDraw.Draw(canvas).text((10, 10), lbl, fill=255, font=font)
        bb = canvas.getbbox()
        tight = canvas.crop(bb).filter(ImageFilter.GaussianBlur(radius=0.6))
        tmpls[st] = tight
    return tmpls


def _match_callout(obs_crop: Image.Image, tmpls: dict[str, Image.Image]) -> tuple[str, float]:
    """Match observed red callout mask against rendered templates via normalized correlation."""
    bb = obs_crop.getbbox()
    if not bb:
        return SYM_TYPES[0], -1.0
    obs = obs_crop.crop(bb).filter(ImageFilter.GaussianBlur(radius=0.6))
    ow, oh = obs.size

    # Canonical size (72x26) preserving aspect ratio via padding so width differences (+16A vs +防溅) help!
    cw, ch = 84, 28
    scale = min((cw - 4) / max(1, ow), (ch - 4) / max(1, oh))
    nw = max(4, int(round(ow * scale)))
    nh = max(4, int(round(oh * scale)))
    obs_norm = Image.new("L", (cw, ch), 0)
    obs_norm.paste(obs.resize((nw, nh), RESAMPLE_BILINEAR), ((cw - nw) // 2, (ch - nh) // 2))
    ob = obs_norm.tobytes()
    o_mean = sum(ob) / len(ob)
    o_dev = [v - o_mean for v in ob]
    o_norm = math.sqrt(sum(d * d for d in o_dev)) + 1e-9

    best_st = SYM_TYPES[0]
    best_score = -1e9
    for st, tmpl in tmpls.items():
        tw, th = tmpl.size
        t_scale = min((cw - 4) / max(1, tw), (ch - 4) / max(1, th))
        tnw = max(4, int(round(tw * t_scale)))
        tnh = max(4, int(round(th * t_scale)))
        # Aspect-ratio consistency bonus + shift-tolerant NCC
        ar_obs = ow / max(1.0, float(oh))
        ar_tmp = tw / max(1.0, float(th))
        ar_pen = 0.08 * abs(ar_obs - ar_tmp)

        res_t = tmpl.resize((tnw, tnh), RESAMPLE_BILINEAR)
        for dx in (-2, 0, 2):
            for dy in (-1, 0, 1):
                t_norm_im = Image.new("L", (cw, ch), 0)
                t_norm_im.paste(res_t, ((cw - tnw) // 2 + dx, (ch - tnh) // 2 + dy))
                tb = t_norm_im.tobytes()
                t_mean = sum(tb) / len(tb)
                t_dev = [v - t_mean for v in tb]
                t_norm = math.sqrt(sum(d * d for d in t_dev)) + 1e-9
                ncc = sum(a * b for a, b in zip(o_dev, t_dev)) / (o_norm * t_norm) - ar_pen
                if ncc > best_score:
                    best_score = ncc
                    best_st = st
    return best_st, best_score


def _analyze_revision_photo(
    photo_path: Path,
    bp_info: dict[str, Any],
) -> dict[str, Any]:
    bp: Image.Image = bp_info["bp"]
    fp_box = bp_info["fp_box"]
    rooms_px = bp_info["rooms_px"]
    orig_symbols = bp_info["orig_symbols"]

    rect = _deskew_photo_to_blueprint(photo_path, bp.size)

    # Isolate NEW red-pen ink = (red in rectified photo) MINUS (dilated red wire in original blueprint)
    bp_red = _red_chroma_mask(bp.crop(fp_box), 40, 40, 115).filter(ImageFilter.MaxFilter(9))
    rect_red = _red_chroma_mask(rect.crop(fp_box), 55, 55, 130)
    new_red = ImageChops.subtract(rect_red, bp_red)

    # 1) Detect red X deletions over original symbols
    remaining_red = new_red.copy()
    rem_draw = ImageDraw.Draw(remaining_red)
    clean_rect_red = rect_red.copy()
    clean_draw = ImageDraw.Draw(clean_rect_red)
    deleted_symbols: list[dict[str, Any]] = []

    for s in orig_symbols:
        sx = int(round(s["x"])) - fp_box[0]
        sy = int(round(s["y"])) - fp_box[1]
        # A genuine red X crosses directly through (sx, sy) and hits >= 3 of the 4 diagonal quadrants!
        core = new_red.crop((max(0, sx - 11), max(0, sy - 11),
                             min(new_red.width, sx + 12), min(new_red.height, sy + 12)))
        core_px = core.tobytes().count(255)
        if core_px < 40:
            continue
        q_boxes = [
            (sx - 22, sy - 22, sx, sy),
            (sx, sy - 22, sx + 22, sy),
            (sx - 22, sy, sx, sy + 22),
            (sx, sy, sx + 22, sy + 22),
        ]
        quad_hits = 0
        for qx0, qy0, qx1, qy1 in q_boxes:
            qw = new_red.crop((max(0, qx0), max(0, qy0),
                               min(new_red.width, qx1), min(new_red.height, qy1)))
            if qw.tobytes().count(255) >= 18:
                quad_hits += 1
        if quad_hits >= 3:
            deleted_symbols.append(s)
            # Erase ONLY the two diagonal X strokes (not a huge square!) so nearby callout text stays intact
            rad = 26
            for d_obj in (rem_draw, clean_draw):
                d_obj.line([(sx - rad, sy - rad), (sx + rad, sy + rad)], fill=0, width=13)
                d_obj.line([(sx + rad, sy - rad), (sx - rad, sy + rad)], fill=0, width=13)
                d_obj.ellipse([sx - 10, sy - 10, sx + 10, sy + 10], fill=0)

    # 2) Cluster remaining red-pen ink into individual additions (+ 1 voided mark)
    raw_comps = _connected_components(remaining_red, min_pixels=8)
    # Merge components whose expanded bounding boxes overlap (links circle + callout + optional "作废按原图")
    boxes = [list(c["bbox"]) + [c["count"]] for c in raw_comps]
    merged = True
    while merged:
        merged = False
        new_boxes: list[list[int]] = []
        used = [False] * len(boxes)
        for i in range(len(boxes)):
            if used[i]:
                continue
            x0, y0, x1, y1, cnt = boxes[i]
            used[i] = True
            changed = True
            while changed:
                changed = False
                for j in range(len(boxes)):
                    if used[j]:
                        continue
                    ax0, ay0, ax1, ay1, acnt = boxes[j]
                    if not (ax1 + 22 < x0 or ax0 - 22 > x1 or ay1 + 22 < y0 or ay0 - 22 > y1):
                        x0 = min(x0, ax0)
                        y0 = min(y0, ay0)
                        x1 = max(x1, ax1)
                        y1 = max(y1, ay1)
                        cnt += acnt
                        used[j] = True
                        changed = True
                        merged = True
            new_boxes.append([x0, y0, x1, y1, cnt])
        boxes = new_boxes

    # Filter out tiny noise clusters (true red additions have >= 300 red pixels)
    clusters = [b for b in boxes if b[4] >= 250]

    callout_tmpls = _build_callout_templates()
    additions: list[dict[str, Any]] = []
    voided_clusters: list[dict[str, Any]] = []

    for x0, y0, x1, y1, cnt in clusters:
        ch = y1 - y0
        cw = x1 - x0
        # Map cluster center to room
        cx_abs = fp_box[0] + (x0 + x1) / 2.0
        cy_abs = fp_box[1] + (y0 + y1) / 2.0
        room = None
        for rm, (rx0, ry0, rx1, ry1) in rooms_px.items():
            if rx0 <= cx_abs <= rx1 and ry0 <= cy_abs <= ry1:
                room = rm
                break

        # Voided mark ("作废按原图") has bold cross-out + second text line underneath -> height >= 58px!
        sub_mask = remaining_red.crop((x0, y0, x1, y1))
        bottom_band_px = 0
        if ch >= 54:
            bottom_band_px = sub_mask.crop((0, 46, cw, ch)).tobytes().count(255)
        if ch >= 56 and bottom_band_px >= 120:
            voided_clusters.append({"room": room, "bbox": (x0, y0, x1, y1), "height": ch})
            continue

        # Use X-cleaned rect_red inside the detected cluster box so original red wires
        # covered by the callout's white halo don't get punched out of the callout text!
        raw_sub = clean_rect_red.crop((x0, y0, x1, y1))
        # Split normal addition into left circle (~42px) and right callout text (+五孔/+16A/+防溅/+单控/+双控)
        cc = _col_counts(raw_sub)
        # Look for valley between x = 34 and x = min(cw - 12, 52)
        v_lo = min(34, cw - 1)
        v_hi = min(54, cw - 10)
        if v_hi > v_lo:
            split_x = min(range(v_lo, v_hi), key=lambda i: cc[i])
        else:
            split_x = min(42, cw // 2)

        text_crop = raw_sub.crop((split_x, 0, cw, ch))
        sym_type, score = _match_callout(text_crop, callout_tmpls)
        additions.append({
            "room": room,
            "type": sym_type,
            "score": score,
            "bbox": (x0, y0, x1, y1),
        })

    return {
        "deleted_symbols": deleted_symbols,
        "additions": additions,
        "voided_clusters": voided_clusters,
    }


# ---------------------------------------------------------------- 7. Main Solve Entrypoint

def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)

    quote = _parse_quote_xlsx(workdir / "工长增项报价单.xlsx")
    chat = _parse_chat_log(workdir / "业主施工群.txt", quote["extra_items"])

    ocr = MonoOCR()
    bp_info = _parse_blueprint(workdir / "水电与户型施工图.png", ocr)
    rev = _analyze_revision_photo(workdir / "现场变更拍屏.jpg", bp_info)

    # 1) Electrical point counts (orig - red X deletions + valid red additions excluding voided & chat-canceled)
    counts = {st: 0 for st in SYM_TYPES}
    for s in bp_info["orig_symbols"]:
        counts[s["type"]] += 1
    for s in rev["deleted_symbols"]:
        counts[s["type"]] -= 1

    canceled_pairs = list(chat["chat_canceled"])
    for a in rev["additions"]:
        pair = (a["room"], a["type"])
        if pair in canceled_pairs:
            canceled_pairs.remove(pair)
            continue
        counts[a["type"]] += 1

    total_points = sum(counts.values())

    # 2) Paint area (m²) for painted_rooms only, deducting all doors (both sides if interior) & windows
    h_ceil = bp_info["h_ceil"]
    paint_mm2 = 0
    for rm in chat["painted_rooms"]:
        rw, rd = bp_info["rooms_mm_size"][rm]
        gross = 2 * (rw + rd) * h_ceil
        deduct = 0
        for d in bp_info["doors"]:
            if rm in d["rooms"]:
                deduct += d["w"] * d["h"]
        for w in bp_info["windows"]:
            if w["room"] == rm:
                deduct += w["w"] * w["h"]
        paint_mm2 += (gross - deduct)
    paint_area_m2 = paint_mm2 / 1_000_000.0

    # 3) Blue circuit wire length (m)
    wire_length_m = bp_info["wire_length_m"]

    # 4) Actual payable total & overcharge amount (RMB)
    up = quote["unit_prices"]
    true_points_cost = sum(counts[st] * up[st] for st in SYM_TYPES)
    true_wire_cost = round(wire_length_m, 2) * up["wire"]
    true_paint_cost = round(paint_area_m2, 2) * up["paint"]
    true_extras_cost = sum(
        it["subtotal"]
        for it in quote["extra_items"]
        if it["name"] not in chat["excluded_extras"]
    )
    true_total = true_points_cost + true_wire_cost + true_paint_cost + true_extras_cost
    overcharge_rmb = quote["foreman_claimed_total"] - true_total

    out_text = (
        f"实装点位总数：{total_points}\n"
        f"实测乳胶漆面积：{paint_area_m2:.2f}\n"
        f"插座回路布线长度：{wire_length_m:.2f}\n"
        f"工长多报金额：{overcharge_rmb:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out_text, encoding="utf-8")
