"""Independent reference solution for F01 (video_screen_recording).

Reads ONLY from workdir (录屏.mp4 + 系统已知提示说明.txt). Never imports gen.py.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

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

OCR_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_=.:/[] "


def _load_mono(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in MONO_FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


class MonoOCR:
    """Pure-PIL template OCR for monospace text extracted from decoded video frames."""

    def __init__(self, size: int, charset: str = OCR_CHARS) -> None:
        self.size = size
        self.font = _load_mono(size)
        self.adv = float(self.font.getlength("M"))
        self.cell_w = max(6, int(round(self.adv)))
        bb = self.font.getbbox("[]Ag09_")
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
            rows = [grid[(y0 + r) * gw + x0:(y0 + r) * gw + x0 + cw] for r in range(ch)]
            return b"".join(rows)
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

    @staticmethod
    def _l1(a: bytes, b: bytes) -> int:
        return sum(abs(x - y) for x, y in zip(a, b))

    def _best_char(self, patch: bytes, chars: list[str]) -> tuple[str, int]:
        pmass = sum(1 for v in patch if v > 80)
        if pmass == 0 and " " in chars:
            return " ", 0
        best_c = chars[0]
        best_e = 10**9
        # Fast pass over templates with similar ink mass; fallback to all if needed
        lo = max(0, int(pmass * 0.45) - 6)
        hi = int(pmass * 1.75) + 12
        cands = [ch for ch in chars if lo <= self.templates[ch][1] <= hi]
        if not cands:
            cands = chars
        for ch in cands:
            e = self._l1(patch, self.templates[ch][0])
            if e < best_e:
                best_e = e
                best_c = ch
        return best_c, best_e

    def read_line(self, fg_img: Image.Image, charset: str | None = None) -> str:
        """Read a single horizontal monospace line from a grayscale foreground image (ink=bright)."""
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

        n_cal = max(1, min(3, int((max_x - min_x + self.adv) / self.adv)))
        best_score = 10**12
        best_xy = (min_x, max(0, min_y - self.y_pad - 2))
        non_space = [c for c in chars if c != " "]
        for dy in range(min_y - self.y_pad - 5, min_y - self.y_pad + 2):
            for dx in range(min_x - 3, min_x + 2):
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
        n_slots = int((max_x - bx + self.adv) / self.adv) + 1
        out: list[str] = []
        for k in range(n_slots):
            cx = int(round(bx + k * self.adv))
            if cx >= gw:
                break
            patch = self._crop_cell(grid, gw, gh, cx, by)
            best_c, _ = self._best_char(patch, chars)
            out.append(best_c)
        return "".join(out).strip()


def _ffprobe_video(path: Path) -> tuple[int, int, float]:
    p = subprocess.run(
        [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_streams", str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(p.stdout)
    vs = [s for s in info["streams"] if s.get("codec_type") == "video"][0]
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    return w, h, fps


def _iter_raw_frames(path: Path, w: int, h: int, vf: str | None = None):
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
            yield idx, buf
            idx += 1
    finally:
        proc.stdout.close()
        proc.wait()


def _parse_note(note_path: Path) -> list[tuple[str, str]]:
    text = note_path.read_text(encoding="utf-8", errors="replace")
    params: list[tuple[str, str]] = []
    for ln in text.splitlines():
        m = re.match(r"^\s*[-*]\s*([^：:]+?)\s*[：:]\s*默认\s+(\S+)", ln)
        if m:
            params.append((m.group(1).strip(), m.group(2).strip()))
    return params


def _find_dropdown_rows(cfg_img: Image.Image) -> list[tuple[int, int]]:
    px = cfg_img.load()
    rows: list[tuple[int, int]] = []
    y = 120
    while y < 345:
        r, g, b = px[460, y]
        if r < 195 and g < 205 and b < 220:
            y0 = y
            y_end = None
            for yy in range(y0 + 24, min(350, y0 + 44)):
                rr, gg, bb = px[460, yy]
                if rr < 195 and gg < 205 and bb < 220:
                    y_end = yy
                    break
            if y_end is not None:
                rows.append((y0, y_end))
                y = y_end + 4
                continue
        y += 1
    return rows


def _extract_dark_ink_crop(img: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    crop = img.crop(box).convert("L")
    return crop.point(lambda v: max(0, 255 - v) if v < 210 else 0)


def _extract_bright_ink_crop(img: Image.Image, box: tuple[int, int, int, int], thresh: int = 160) -> Image.Image:
    crop = img.crop(box).convert("L")
    return crop.point(lambda v: v if v >= thresh else 0)


def _extract_colored_log_crop(img: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    crop = img.crop(box)
    cw, ch = crop.size
    out = Image.new("L", (cw, ch), 0)
    src = crop.load()
    dst = out.load()
    for y in range(ch):
        for x in range(cw):
            r, g, b = src[x, y]
            lum = max(r, g, b)
            if lum > 110:
                dst[x, y] = min(255, int((lum - 80) * 1.45))
    return out


def _box_diff(im1: Image.Image, im2: Image.Image, box: tuple[int, int, int, int]) -> float:
    b1 = im1.crop(box).convert("L").tobytes()
    b2 = im2.crop(box).convert("L").tobytes()
    return sum(abs(a - b) for a, b in zip(b1, b2)) / len(b1)


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    sparse_2s: bool = False,
    pick_red_herring: bool = False,
    pick_reverted: bool = False,
) -> None:
    workdir = Path(workdir)
    video_p = workdir / "录屏.mp4"
    note_p = workdir / "系统已知提示说明.txt"
    params = _parse_note(note_p)

    w, h, fps = _ffprobe_video(video_p)
    vf = "fps=0.5" if sparse_2s else None
    step_sec = 2.0 if sparse_2s else (1.0 / fps)

    def rgb_at(buf: bytes, x: int, y: int) -> tuple[int, int, int]:
        off = (y * w + x) * 3
        return buf[off], buf[off + 1], buf[off + 2]

    toast_hits: list[tuple[float, bytes]] = []
    cfg_raws: list[bytes] = []
    export_started = False
    first_cfg_raw: bytes | None = None
    final_cfg_raw: bytes | None = None
    fatal_crops: list[Image.Image] = []
    last_terminal_raw: bytes | None = None

    for idx, buf in _iter_raw_frames(video_p, w, h, vf=vf):
        t_sec = idx * step_sec

        # 1. Detect dark-red Toast in bottom-right (fast 9-point probe inside box)
        r1, g1, b1 = rgb_at(buf, 500, 360)
        r2, g2, b2 = rgb_at(buf, 700, 360)
        r3, g3, b3 = rgb_at(buf, 700, 420)
        if (r1 > 125 and g1 < 55 and b1 < 55
                and r2 > 125 and g2 < 55 and b2 < 55
                and r3 > 125 and g3 < 55 and b3 < 55):
            toast_hits.append((t_sec, buf))

        # 2. Tab 2 ("导出配置") check using left tab padding (310, 96) & Tab 3 padding (436, 96)
        t2_r, t2_g, _ = rgb_at(buf, 310, 96)
        t3_r, t3_g, _ = rgb_at(buf, 436, 96)
        if t2_r > 235 and t2_g > 235 and t3_r < 220:
            pr, pg, pb = rgb_at(buf, 212, 366)
            is_exporting = (pb > 180 and pr < 90) or (pr > 180 and pg < 80)
            if first_cfg_raw is None:
                first_cfg_raw = buf
            if not is_exporting and not export_started:
                final_cfg_raw = buf
                if pick_reverted and (idx % 4 == 0 or sparse_2s):
                    cfg_raws.append(buf)
            elif is_exporting:
                export_started = True

        # 3. Tab 3 ("运行日志") check: Tab 3 white + dark terminal interior
        if t3_r > 235 and t3_g > 235 and rgb_at(buf, 220, 200)[0] < 35:
            last_terminal_raw = buf
            if len(fatal_crops) < 2:
                for row_i in range(11):
                    ry = 140 + row_i * 25
                    # Check crimson highlight or bright red text pixels across row
                    red_hits = 0
                    for xx in range(260, 680, 12):
                        rr, gg, bb = rgb_at(buf, xx, ry + 11)
                        if rr > 180 and gg < 115 and bb < 115:
                            red_hits += 1
                    br, bg, bb_ = rgb_at(buf, 740, ry + 11)
                    bg_crimson = br > 50 and bg < 30 and bb_ < 40 and (br - bg) > 30
                    if red_hits >= 5 or bg_crimson:
                        img = Image.frombytes("RGB", (w, h), buf)
                        fatal_crops.append(img.crop((180, ry, 816, ry + 25)))
                        break

    ocr_22 = MonoOCR(22, "0123456789ERR- ")
    ocr_20 = MonoOCR(20, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ- ")
    ocr_16 = MonoOCR(16)

    # --- Answer 1 & 3: Error code & Toast first appearance time ---
    if pick_red_herring:
        err_code = "WARN-104"
        toast_sec = 0
    elif toast_hits:
        toast_sec = int(toast_hits[0][0])
        mid_img = Image.frombytes("RGB", (w, h), toast_hits[len(toast_hits) // 2][1])
        code_fg = _extract_bright_ink_crop(mid_img, (545, 372, 740, 406), thresh=185)
        raw_code = ocr_22.read_line(code_fg, "0123456789ERR- ")
        m = re.search(r"ERR-\d{4}", raw_code)
        err_code = m.group(0) if m else raw_code
    else:
        err_code = "WARN-104"
        toast_sec = 0

    # --- Answer 2: Fatal batch ID ---
    batch_id = ""
    for crop in fatal_crops:
        fg = _extract_colored_log_crop(crop, (0, 0, crop.width, crop.height))
        line_txt = ocr_16.read_line(fg)
        if "FATAL" in line_txt:
            m = re.search(r"batch=(B\d{4}-\d{2})", line_txt)
            if m:
                batch_id = m.group(1)
                break
    if not batch_id and last_terminal_raw is not None:
        last_img = Image.frombytes("RGB", (w, h), last_terminal_raw)
        px = last_img.load()
        for row_i in range(11):
            ry = 140 + row_i * 25
            orange_cnt = sum(
                1 for xx in range(260, 700, 8)
                if px[xx, ry + 11][0] > 190 and 100 <= px[xx, ry + 11][1] <= 175 and px[xx, ry + 11][2] < 100
            )
            if orange_cnt >= 6:
                fg = _extract_colored_log_crop(last_img, (180, ry, 816, ry + 25))
                line_txt = ocr_16.read_line(fg)
                m = re.search(r"batch=(B\d{4}-\d{2})", line_txt)
                if m:
                    batch_id = m.group(1)
                    break

    # --- Answer 4: Effective modified parameter & final value ---
    param_name = params[0][0] if params else ""
    param_val = ""
    if first_cfg_raw is not None and final_cfg_raw is not None:
        first_cfg_img = Image.frombytes("RGB", (w, h), first_cfg_raw)
        final_cfg_img = Image.frombytes("RGB", (w, h), final_cfg_raw)
        rows = _find_dropdown_rows(first_cfg_img)
        if pick_reverted:
            best_rev_idx = -1
            best_rev_diff = 0.0
            for i, (y0, y1) in enumerate(rows):
                box = (368, y0 + 4, 535, y1 - 4)
                if _box_diff(first_cfg_img, final_cfg_img, box) < 5.0:
                    for raw_mf in cfg_raws:
                        mf = Image.frombytes("RGB", (w, h), raw_mf)
                        # Check this row is closed (white interior near right arrow) and changed
                        if mf.getpixel((520, (y0 + y1) // 2))[0] > 240:
                            # Make sure no open menu border overlaps the top of this row
                            d = _box_diff(first_cfg_img, mf, box)
                            if d > 8.0 and d > best_rev_diff:
                                best_rev_diff = d
                                best_rev_idx = i
                                fg = _extract_dark_ink_crop(mf, box)
                                param_val = ocr_20.read_line(fg, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ- ")
            if 0 <= best_rev_idx < len(params):
                param_name = params[best_rev_idx][0]
        else:
            diffs = [
                (_box_diff(first_cfg_img, final_cfg_img, (368, y0 + 4, 535, y1 - 4)), i, y0, y1)
                for i, (y0, y1) in enumerate(rows)
            ]
            diffs.sort(reverse=True)
            if diffs and diffs[0][1] < len(params):
                _, best_i, y0, y1 = diffs[0]
                param_name = params[best_i][0]
                fg = _extract_dark_ink_crop(final_cfg_img, (368, y0 + 4, 535, y1 - 4))
                param_val = ocr_20.read_line(fg, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ- ")

    out_text = (
        f"错误码：{err_code}\n"
        f"出错批次：{batch_id}\n"
        f"报错时间：00:{toast_sec:02d}\n"
        f"修改参数：{param_name} = {param_val}\n"
    )
    (workdir / "视频排查.txt").write_text(out_text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
