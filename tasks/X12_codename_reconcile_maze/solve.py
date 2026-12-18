"""Independent reference solution for X12 (codename_reconcile_maze).

Reads ONLY from workdir (合同台账.xlsx, 合同原件/*.docx, 验收与发票/*,
邮件归档/*.eml, 沟通记录/*.txt, 会议纪要/*.txt). NEVER imports gen.py.
Uses pure Python 3.10+ stdlib + PIL + lib.xlsx + lib.docx.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import os
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from lib.common import read_text_any
from lib.docx import read_docx
from lib.xlsx import read_xlsx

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


def _d2(val: Decimal | int | float | str) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- Pure-PIL Scanned Image OCR

class MonoLineOCR:
    """Font-size-agnostic pure-PIL template OCR for scanned monospace codes and amounts."""

    def __init__(self, charset: str = "0123456789.,-QHPRMB") -> None:
        font_path = None
        for p in MONO_FONT_CANDIDATES:
            if os.path.exists(p):
                font_path = p
                break
        if font_path is None:
            raise RuntimeError("No monospace font available for PIL template OCR")
        self.ref_size = 36
        self.font = ImageFont.truetype(font_path, self.ref_size)
        self.canon_h = 26
        self.canon_w = 22

        # Establish vertical line band [ref_y0, ref_y1] using clean baseline characters (no Q/comma descender!)
        probe = Image.new("L", (260, 80), 255)
        ImageDraw.Draw(probe).text((10, 10), "08HP26", fill=0, font=self.font)
        bb = ImageOps.invert(probe).getbbox()
        assert bb is not None
        self.ref_y0 = bb[1]
        self.ref_y1 = bb[3]
        self.ref_h = max(1, self.ref_y1 - self.ref_y0)

        self.templates: dict[str, Image.Image] = {}
        for ch in charset:
            self.templates[ch] = self._render_template(ch)

    def _render_template(self, ch: str) -> Image.Image:
        canvas = Image.new("L", (80, 80), 255)
        ImageDraw.Draw(canvas).text((12, 10), ch, fill=0, font=self.font)
        inv = ImageOps.invert(canvas)
        bb = inv.getbbox()
        if bb is None:
            return Image.new("L", (self.canon_w, self.canon_h), 0)
        # Keep exact vertical position within [ref_y0, ref_y1] so '.' vs ',' vs '-' stay distinct!
        strip = inv.crop((bb[0], self.ref_y0, bb[2], self.ref_y1))
        sw, sh = strip.size
        nw = max(2, min(self.canon_w, int(round(sw * self.canon_h / max(1, sh)))))
        resized = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        out = Image.new("L", (self.canon_w, self.canon_h), 0)
        out.paste(resized, ((self.canon_w - nw) // 2, 0))
        return out

    def _match_char(self, crop_inv: Image.Image, allowed: str) -> str:
        sw, sh = crop_inv.size
        nw = max(2, min(self.canon_w, int(round(sw * self.canon_h / max(1, sh)))))
        resized = crop_inv.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        cand = Image.new("L", (self.canon_w, self.canon_h), 0)
        cand.paste(resized, ((self.canon_w - nw) // 2, 0))
        best_c = allowed[0]
        best_err = 10**12
        for ch in allowed:
            tmpl = self.templates[ch]
            diff = ImageChops.difference(cand, tmpl)
            hist = diff.histogram()
            err = sum(i * hist[i] for i in range(1, 256))
            if err < best_err:
                best_err = err
                best_c = ch
        return best_c

    def read_strip(self, gray_img: Image.Image, allowed: str) -> str:
        """Read a single horizontal line crop (dark text on light paper) using column projection."""
        # Invert so ink is bright (0..255); threshold out paper noise
        inv = ImageOps.invert(gray_img).point(lambda v: v if v > 85 else 0)
        w, h = inv.size
        px = inv.load()

        # Tight vertical band of tall characters (25% of peak row ink cleanly excludes comma/Q descenders at ANY font size!)
        row_ink = [sum(1 for x in range(w) if px[x, y] > 90) for y in range(h)]
        peak_ink = max(row_ink) if row_ink else 0
        thr = max(4, int(peak_ink * 0.25))
        ys = [y for y, c in enumerate(row_ink) if c >= thr]
        if len(ys) < 6:
            ys = [y for y, c in enumerate(row_ink) if c >= 2]
        if len(ys) < 6:
            return ""
        y0, y1 = min(ys), max(ys) + 1

        # Column ink projection inside [y0, min(h, y1 + 4)] so comma descenders are included in column check
        y_col1 = min(h, y1 + 4)
        col_ink = [sum(1 for y in range(y0, y_col1) if px[x, y] > 90) for x in range(w)]
        runs: list[tuple[int, int]] = []
        in_run = False
        sx = 0
        for x, c in enumerate(col_ink):
            if c > 0 and not in_run:
                in_run = True
                sx = x
            elif c == 0 and in_run:
                in_run = False
                if x - sx >= 2:
                    runs.append((sx, x))
        if in_run and w - sx >= 2:
            runs.append((sx, w))

        out: list[str] = []
        for x0, x1 in runs:
            glyph_crop = inv.crop((x0, y0, x1, y1))
            if sum(glyph_crop.histogram()[90:]) < 5:
                continue
            ch = self._match_char(glyph_crop, allowed)
            # Disambiguate '.' vs ',' using descender ink strictly below digit baseline y1!
            if ch in (".", ",") and "." in allowed and "," in allowed:
                below = inv.crop((x0, y1, x1, min(h, y1 + 5)))
                has_tail = sum(below.histogram()[70:]) >= 2
                ch = "," if has_tail else "."
            out.append(ch)
        return "".join(out)


def _clean_red_channel_no_grid(img: Image.Image) -> Image.Image:
    """Fast red-channel extraction (erases red seals!) and straight table grid-line removal."""
    r_ch = img.convert("RGB").split()[0]
    w, h = r_ch.size
    clean = r_ch.copy()
    px = clean.load()
    # Sample every 4th pixel along each row/col to find long straight grid lines (16x faster!)
    row_thresh = int((w // 4) * 0.35)
    for y in range(h):
        dark = 0
        for x in range(0, w, 4):
            if px[x, y] < 130:
                dark += 1
        if dark > row_thresh:
            for x in range(w):
                px[x, y] = 250
    col_thresh = int((h // 4) * 0.25)
    for x in range(w):
        dark = 0
        for y in range(0, h, 4):
            if px[x, y] < 130:
                dark += 1
        if dark > col_thresh:
            for y in range(h):
                px[x, y] = 250
    return clean


def _parse_ocr_money(raw: str) -> Decimal | None:
    """Parse monetary figure like '18,200.00' (tolerant of '.' vs ',' dot/comma confusion)."""
    m = re.search(r"(\d{1,3}(?:[.,]\d{3})*|\d+)[.,](\d{2})(?!\d)", raw)
    if not m:
        return None
    whole = re.sub(r"[.,]", "", m.group(1))
    cents = m.group(2)
    return _d2(f"{whole}.{cents}")


def _find_text_bands(gray_img: Image.Image, x0: int, x1: int, min_h: int = 10) -> list[tuple[int, int]]:
    """Find horizontal [y0, y1] bands containing text ink in column slice [x0, x1]."""
    w, h = gray_img.size
    x0 = max(0, x0)
    x1 = min(w, x1)
    px = gray_img.load()
    bands: list[tuple[int, int]] = []
    in_b = False
    sy = 0
    for y in range(h):
        cnt = sum(1 for x in range(x0, x1) if px[x, y] < 120)
        if cnt >= 4 and not in_b:
            in_b = True
            sy = y
        elif cnt < 4 and in_b:
            in_b = False
            if y - sy >= min_h:
                bands.append((max(0, sy - 2), min(h, y + 2)))
    if in_b and h - sy >= min_h:
        bands.append((max(0, sy - 2), h))
    return bands


def _ocr_scanned_docs(workdir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Decimal]]:
    """OCR all PNGs in 验收与发票/ independently.

    Returns:
      invoice_ocr: pid -> {"items": [Decimal, ...], "true_sum": Decimal, "printed_sum": Decimal}
      prepay_ocr:  pid -> Decimal paid amount from bank receipt
    """
    ocr = MonoLineOCR()
    invoice_ocr: dict[str, dict[str, Any]] = {}
    prepay_ocr: dict[str, Decimal] = {}

    adir = workdir / "验收与发票"
    if not adir.is_dir():
        return invoice_ocr, prepay_ocr

    for png in sorted(adir.glob("*.png")):
        img = Image.open(png).convert("RGB")
        w, h = img.size
        clean = _clean_red_channel_no_grid(img)

        # Case A: Itemized settlement sheet (contains multiple right-column numeric rows)
        m_pid_fn = re.search(r"(P\d{2})", png.stem.upper())
        if "结算" in png.stem or (m_pid_fn and h > w):
            pid = m_pid_fn.group(1) if m_pid_fn else ""
            # Also verify PID from upper-left metadata area if not from filename
            if not pid:
                top_bands = _find_text_bands(clean, int(w * 0.18), int(w * 0.40))
                for y0, y1 in top_bands[:3]:
                    txt = ocr.read_strip(clean.crop((int(w * 0.18), y0, int(w * 0.40), y1)), "P0123456789")
                    mp = re.search(r"P\d{2}", txt)
                    if mp:
                        pid = mp.group(0)
                        break

            # Read numeric column in the table (right side x > 72% width, below header y > 35% height)
            col_x0, col_x1 = int(w * 0.72), w - 20
            bands = _find_text_bands(clean, col_x0, col_x1, min_h=12)
            amounts: list[Decimal] = []
            for y0, y1 in bands:
                if y0 < int(h * 0.38):
                    continue
                if y0 > int(h * 0.80):
                    break
                raw = ocr.read_strip(clean.crop((col_x0, y0, col_x1, y1)), "0123456789.,")
                val = _parse_ocr_money(raw)
                if val is not None:
                    amounts.append(val)

            if pid and len(amounts) >= 3:
                items = amounts[:-1]
                printed_sum = amounts[-1]
                true_sum = _d2(sum(items, Decimal("0.00")))
                invoice_ocr[pid] = {
                    "items": items,
                    "true_sum": true_sum,
                    "printed_sum": printed_sum,
                }
            continue

        # Case B: Bank electronic payment receipt (landscape form table)
        val_x0, val_x1 = int(w * 0.31), w - 30
        bands = _find_text_bands(clean, val_x0, val_x1, min_h=12)
        found_pid: str | None = None
        found_amt: Decimal | None = None
        for y0, y1 in bands:
            if y0 < int(h * 0.16):
                continue
            crop = clean.crop((val_x0, y0, val_x1, y1))
            # Match structured contract ref QH-YYYY-PNN using exact per-position alphabets (zero 0/Q ambiguity!)
            txt_ref = ocr.read_strip(crop, "QH-P0123456789")
            m_ref = re.search(r"[Q0]H-[0-9Q]{4}-P([0-9Q]{2})", txt_ref)
            if m_ref:
                # Re-read the 2 digits strictly with digit-only alphabet!
                txt_digits = ocr.read_strip(crop, "0123456789-")
                parts_d = txt_digits.split("-")
                if len(parts_d) >= 3 and len(parts_d[-1]) >= 2:
                    found_pid = "P" + parts_d[-1][-2:]
                else:
                    found_pid = "P" + m_ref.group(1).replace("Q", "0")
                continue
            txt_num = ocr.read_strip(crop, "0123456789.,")
            # Avoid matching dates like 2026-05-14 (which have '-' and 4 leading digits before sep)
            if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+[.,]\d{2}", txt_num):
                val = _parse_ocr_money(txt_num)
                if val is not None:
                    found_amt = val
        if found_pid and found_amt is not None:
            prepay_ocr[found_pid] = found_amt

    return invoice_ocr, prepay_ocr


# ---------------------------------------------------------------- Cross-Channel Text Parsers

def _parse_eml_date(raw_date: str) -> dt.datetime:
    try:
        d = email.utils.parsedate_to_datetime(raw_date)
        return d.replace(tzinfo=None)
    except Exception:
        return dt.datetime(2026, 1, 1)


def solve_impl(
    workdir: Path,
    seed: int,
    miss_codename: bool = False,
    trust_printed_invoice: bool = False,
    miss_qa_chat: bool = False,
    hkd_as_rmb: bool = False,
    apply_waived_rh1: bool = False,
    miss_dup_and_prepay: bool = False,
) -> None:
    _ = seed
    workdir = Path(workdir)

    # 1. Read draft ledger 合同台账.xlsx
    wb = read_xlsx(workdir / "合同台账.xlsx")
    sh = wb.first
    projects: dict[str, dict[str, Any]] = {}
    for row in sh.rows(values_only=True)[1:]:
        if not row or not row[0]:
            continue
        pid = str(row[0]).strip().upper()
        if not re.fullmatch(r"P\d{2}", pid):
            continue
        projects[pid] = {
            "pid": pid,
            "name": str(row[1] or "").strip(),
            "vendor_full": str(row[2] or "").strip(),
            "ledger_amt": _d2(row[3] or 0),
            "ledger_paid": _d2(row[4] or 0),
            "pm": str(row[6] or "").strip(),
            "sla_pct": 0,
            "hkd_rate": None,
            "hkd_amt": None,
            "module": "",
            "batch_id": "",
            "dlv_hash": "",
            "accept_date": "",
        }

    # 2. Read all 10 contracts in 合同原件/*.docx
    cdir = workdir / "合同原件"
    for pfile in sorted(cdir.glob("*.docx")):
        m = re.search(r"(P\d{2})", pfile.stem.upper())
        if not m or m.group(1) not in projects:
            continue
        pid = m.group(1)
        txt = read_docx(pfile).all_text()
        rec = projects[pid]

        m_mod = re.search(r"核心技术交付模块包括：([^、，。\n]+)", txt)
        if m_mod:
            rec["module"] = m_mod.group(1).strip()

        m_sla = re.search(r"质量违约条款.*?合同总额的\s*(\d+)%\s*扣除质量违约金", txt)
        if m_sla:
            rec["sla_pct"] = int(m_sla.group(1))

        if "HKD" in txt and ("均代表港币" in txt or "特指港币" in txt):
            m_rate = re.search(r"1\s*HKD\s*=\s*([0-9.]+)\s*RMB", txt)
            if m_rate:
                rec["hkd_rate"] = Decimal(m_rate.group(1))
            m_dol = re.search(r"\$([\d,]+(?:\.\d{2})?)", txt)
            if m_dol:
                rec["hkd_amt"] = _d2(m_dol.group(1).replace(",", ""))

    # 3. Read all acceptance slips in 验收与发票/*.txt
    adir = workdir / "验收与发票"
    for af in sorted(adir.glob("*.txt")):
        txt = read_text_any(af)
        m_pid = re.search(r"项目编号：(P\d{2})", txt)
        if not m_pid or m_pid.group(1) not in projects:
            continue
        rec = projects[m_pid.group(1)]
        m_b = re.search(r"工单签收批号：(\S+)", txt)
        m_h = re.search(r"交付物SHA256校验码：(\S+)", txt)
        m_d = re.search(r"验收签收日期：(\d{4}-\d{2}-\d{2})", txt)
        if m_b:
            rec["batch_id"] = m_b.group(1).strip()
        if m_h:
            rec["dlv_hash"] = m_h.group(1).strip()
        if m_d:
            rec["accept_date"] = m_d.group(1).strip()

    # 4. Scan all emails in 邮件归档/*.eml
    codename_to_pid: dict[str, str] = {}
    merged_subs: dict[str, str] = {}  # sub_vendor -> parent_vendor
    pm_approve_time: dict[str, dt.datetime] = {}
    overdue_complaints: dict[str, list[tuple[dt.datetime, int]]] = {}
    overdue_waivers: dict[str, list[dt.datetime]] = {}

    edir = workdir / "邮件归档"
    for ef in sorted(edir.glob("*.eml")):
        raw = read_text_any(ef)
        parts = raw.split("\n\n", 1)
        hdr_txt = parts[0]
        body = parts[1] if len(parts) > 1 else ""
        m_date = re.search(r"^Date:\s*(.+)$", hdr_txt, re.MULTILINE)
        edt = _parse_eml_date(m_date.group(1).strip()) if m_date else dt.datetime(2026, 1, 1)

        # Codename table
        for m_c in re.finditer(r"(P\d{2})[^。\n]*?内部代号[「“\"']([^」”\"']+)[」”\"']", body):
            codename_to_pid[m_c.group(2).strip()] = m_c.group(1).upper()

        # Subsidiary merger
        m_mer = re.search(r"子公司[「“\"]([^」”\"]+)[」”\"].*?并入母公司[「“\"]([^」”\"]+)[」”\"]", body)
        if m_mer:
            merged_subs[m_mer.group(1).strip()] = m_mer.group(2).strip()

        # PM approval email
        if "功能验收已签字通过" in body or "按合同原价全额安排剩余尾款" in body:
            m_p = re.search(r"(?<![A-Za-z0-9])(P\d{2})(?![A-Za-z0-9])", body)
            if m_p:
                pm_approve_time[m_p.group(1)] = edt

        # Overdue penalty complaint vs waiver
        if "逾期违约金" in body:
            m_p = re.search(r"(?<![A-Za-z0-9])(P\d{2})(?![A-Za-z0-9])", body)
            if m_p:
                pid = m_p.group(1)
                if "免除" in body and "不再扣款" in body:
                    overdue_waivers.setdefault(pid, []).append(edt)
                elif "扣除" in body or "扣20%" in body:
                    m_pct = re.search(r"(\d+)%", body)
                    pct = int(m_pct.group(1)) if m_pct else 20
                    overdue_complaints.setdefault(pid, []).append((edt, pct))

    # 5. Scan all weekly minutes in 会议纪要/*.txt for Phase-2 scope cuts
    cut_pct_by_pid: dict[str, int] = {}
    mdir = workdir / "会议纪要"
    for mf in sorted(mdir.glob("*.txt")):
        txt = read_text_any(mf)
        for para in re.split(r"\n\s*\n", txt):
            m_cut = re.search(r"最终结算总价核定为原合同总额的\s*(\d+)%", para)
            if not m_cut:
                continue
            pct = int(m_cut.group(1))
            m_pid = re.search(r"(?<![A-Za-z0-9])(P\d{2})(?![A-Za-z0-9])", para)
            target_pid = m_pid.group(1) if m_pid else None
            if target_pid is None and not miss_codename:
                for cname, cpid in codename_to_pid.items():
                    if cname in para:
                        target_pid = cpid
                        break
            if target_pid:
                cut_pct_by_pid[target_pid] = pct

    # 6. Scan all 4 chat logs in 沟通记录/*.txt
    qa_penalized_pids: set[str] = set()
    dup_void_policy = False
    cdir_chat = workdir / "沟通记录"
    chat_line_re = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s*([^:]+):\s*(.+)$")

    for cf in sorted(cdir_chat.glob("*.txt")):
        lines = read_text_any(cf).splitlines()
        parsed_msgs: list[tuple[dt.datetime, str, str]] = []
        for ln in lines:
            m = chat_line_re.match(ln.strip())
            if m:
                ts = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                parsed_msgs.append((ts, m.group(2).strip(), m.group(3).strip()))

        for idx, (ts, speaker, msg) in enumerate(parsed_msgs):
            if "重复" in msg and ("核减作废" in msg or "应付0元" in msg):
                dup_void_policy = True

            if not miss_qa_chat and "质量违约" in msg and ("压测" in msg or "SLA" in msg):
                # Check if boss confirms deduction shortly afterwards in the same chat
                window = parsed_msgs[idx : min(len(parsed_msgs), idx + 6)]
                boss_confirms = any(
                    ("作废" in m2 or "扣完违约金" in m2 or "按合同里约定的质量违约比例" in m2)
                    and ("林总" in sp2 or "林志远" in sp2)
                    for _, sp2, m2 in window
                )
                if boss_confirms:
                    # Identify project by vendor short name & module name!
                    for pid, rec in projects.items():
                        v_short = rec["vendor_full"][:4]
                        mod = rec["module"]
                        if (v_short and v_short in msg) and (not mod or mod in msg):
                            t_app = pm_approve_time.get(pid)
                            if t_app is None or ts > t_app:
                                qa_penalized_pids.add(pid)

    # 7. OCR the 2 scanned PNG images in 验收与发票/
    invoice_ocr, prepay_ocr = _ocr_scanned_docs(workdir)

    # 8. Detect duplicate subsidiary billing (identical batch_id & dlv_hash across 2 projects)
    dup_void_pids: set[str] = set()
    if not miss_dup_and_prepay and dup_void_policy:
        by_fp: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for rec in projects.values():
            if rec["batch_id"] and rec["dlv_hash"]:
                by_fp.setdefault((rec["batch_id"], rec["dlv_hash"]), []).append(rec)
        for group in by_fp.values():
            if len(group) >= 2:
                # Sort by acceptance date ascending -> earliest original is kept, later merged-sub duplicate is voided
                group.sort(key=lambda r: (r["accept_date"], r["vendor_full"] in merged_subs))
                for dup_rec in group[1:]:
                    dup_void_pids.add(dup_rec["pid"])

    # 9. Compute exact final_payable_rmb for P01..P10
    rows_out: list[tuple[str, Decimal]] = []
    grand_total = Decimal("0.00")

    for i in range(1, 11):
        pid = f"P{i:02d}"
        rec = projects[pid]
        settled = rec["ledger_amt"]
        paid = rec["ledger_paid"]

        # Trap 4: Bare '$' HKD contract -> convert at locked HKD rate
        if rec["hkd_rate"] is not None and not hkd_as_rmb:
            hkd_base = rec["hkd_amt"] if rec["hkd_amt"] is not None else rec["ledger_amt"]
            settled = _d2(hkd_base * rec["hkd_rate"])

        # Trap 2: Scanned itemized settlement list arithmetic error
        if pid in invoice_ocr and not trust_printed_invoice:
            settled = invoice_ocr[pid]["true_sum"]

        # Trap 1: Codename Phase-2 scope cut from weekly minutes
        if pid in cut_pct_by_pid:
            settled = _d2(settled * Decimal(cut_pct_by_pid[pid]) / Decimal(100))

        # Trap 3: Cross-channel QA stress-test failure override -> deduct contract SLA %
        if pid in qa_penalized_pids and rec["sla_pct"] > 0:
            settled = _d2(settled * Decimal(100 - rec["sla_pct"]) / Decimal(100))

        # Red Herring 1: Overdue penalty (ONLY apply if NOT waived, unless apply_waived_rh1 simulation!)
        if pid in overdue_complaints:
            latest_comp_dt, comp_pct = max(overdue_complaints[pid], key=lambda x: x[0])
            waived = any(w_dt > latest_comp_dt for w_dt in overdue_waivers.get(pid, []))
            if (not waived) or apply_waived_rh1:
                settled = _d2(settled * Decimal(100 - comp_pct) / Decimal(100))

        # Trap 6: Omitted May 30% prepayment from scanned bank receipt PNG
        if not miss_dup_and_prepay and pid in prepay_ocr:
            if paid < prepay_ocr[pid]:
                paid = prepay_ocr[pid]

        # Trap 5: Duplicate subsidiary billing -> void to 0.00
        if pid in dup_void_pids:
            payable = Decimal("0.00")
        else:
            payable = _d2(settled - paid)

        rows_out.append((pid, payable))
        grand_total = _d2(grand_total + payable)

    csv_lines = ["project_id,final_payable_rmb"]
    for pid, amt in rows_out:
        csv_lines.append(f"{pid},{amt:.2f}")
    csv_lines.append(f"TOTAL,{grand_total:.2f}")
    (workdir / "结项尾款.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
