"""Independent reference solution for X05_blind_reconcile_nightmare.

Reads ONLY files in workdir (ZERO imports from gen.py).
Pure Python 3.10+ stdlib + lib/ + PIL.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from lib.common import read_text_any
from lib.docx import read_docx
from lib.xlsx import read_xlsx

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


def _find_font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    raise RuntimeError("No CJK font found")


def _to_cents(val: Any) -> int:
    if isinstance(val, (int, float)):
        return int(round(float(val) * 100))
    s = str(val or "").replace(",", "").replace("¥", "").replace("￥", "").strip()
    return int(round(float(s) * 100))


# ---------------------------------------------------------------- Pure-PIL Template OCR

class ReceiptOCR:
    """Self-contained font-matched OCR using only PIL (red channel suppresses bank stamp)."""

    def __init__(self) -> None:
        self.font_path = _find_font_path()
        self.ref_size = 36
        self.font = ImageFont.truetype(self.font_path, self.ref_size)
        self.canon_h = 26
        self._phrase_cache: dict[str, Image.Image] = {}
        self._char_cache: dict[str, dict[str, Image.Image]] = {}

    def _phrase_tmpl(self, text: str) -> Image.Image:
        if text not in self._phrase_cache:
            c = Image.new("L", (len(text) * self.ref_size * 2 + 40, self.ref_size * 2 + 20), 255)
            ImageDraw.Draw(c).text((12, 12), text, fill=0, font=self.font)
            bb = ImageOps.invert(c).getbbox()
            crop = c.crop(bb)
            cw, ch = crop.size
            nw = max(4, round(cw * self.canon_h / max(1, ch)))
            self._phrase_cache[text] = crop.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
        return self._phrase_cache[text]

    def _char_templates(self, alphabet: str) -> dict[str, Image.Image]:
        if alphabet in self._char_cache:
            return self._char_cache[alphabet]
        probe = Image.new("L", (self.ref_size * 10, self.ref_size * 2 + 20), 255)
        ImageDraw.Draw(probe).text((12, 10), "08REV-,.", fill=0, font=self.font)
        pbb = ImageOps.invert(probe).getbbox()
        y0, y1 = pbb[1], pbb[3]
        tbl: dict[str, Image.Image] = {}
        for ch in alphabet:
            c = Image.new("L", (self.ref_size * 2, self.ref_size * 2 + 20), 255)
            ImageDraw.Draw(c).text((12, 10), ch, fill=0, font=self.font)
            bb = ImageOps.invert(c).getbbox()
            if not bb:
                tbl[ch] = Image.new("L", (24, self.canon_h), 255)
                continue
            strip = c.crop((bb[0], y0, bb[2], y1))
            sw, sh = strip.size
            nw = max(2, min(24, round(sw * self.canon_h / max(1, sh))))
            res = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
            out = Image.new("L", (24, self.canon_h), 255)
            out.paste(res, ((24 - nw) // 2, 0))
            tbl[ch] = out
        self._char_cache[alphabet] = tbl
        return tbl

    def phrase_rms(self, crop_l: Image.Image, phrase: str) -> float:
        tmpl = self._phrase_tmpl(phrase)
        tw, th = tmpl.size
        cw, ch = crop_l.size
        if cw < 4 or ch < 4:
            return 999.0
        rc = cw / ch
        rt = tw / th
        if rc > rt * 1.55 or rc < rt * 0.55:
            return 220.0 + abs(rc - rt) * 20.0
        norm = ImageOps.autocontrast(crop_l)
        resized = norm.resize((tw, th), Image.Resampling.BILINEAR)
        return float(ImageStat.Stat(ImageChops.difference(resized, tmpl)).rms[0])

    @staticmethod
    def _ink_runs(counts: list[int], min_cnt: int = 1, max_gap: int = 1) -> list[tuple[int, int]]:
        runs: list[tuple[int, int]] = []
        in_run = False
        start = 0
        gap = 0
        for i, c in enumerate(counts):
            if c >= min_cnt:
                if not in_run:
                    start = i
                    in_run = True
                gap = 0
            elif in_run:
                gap += 1
                if gap > max_gap:
                    runs.append((start, i - gap + 1))
                    in_run = False
        if in_run:
            runs.append((start, len(counts) - gap))
        return runs

    @staticmethod
    def _row_col_counts(gray: Image.Image, thresh: int = 150) -> tuple[list[int], list[int]]:
        w, h = gray.size
        bw = gray.point(lambda v: 1 if v < thresh else 0)
        px = bw.tobytes()
        row_cnt = [sum(px[y * w : (y + 1) * w]) for y in range(h)]
        tpx = bw.transpose(Image.Transpose.TRANSPOSE).tobytes()
        col_cnt = [sum(tpx[x * h : (x + 1) * h]) for x in range(w)]
        return row_cnt, col_cnt

    def _extract_tight_ink(self, region: Image.Image, thresh: int = 150) -> Image.Image | None:
        bw = region.point(lambda v: 255 if v < thresh else 0)
        bb = bw.getbbox()
        if not bb:
            return None
        return region.crop(bb)

    def orient_upright(self, img: Image.Image) -> tuple[Image.Image, bool]:
        """Return (upright_rgb, is_fx_receipt)."""
        w, h = img.size
        candidates = (
            [img.transpose(Image.Transpose.ROTATE_270), img.transpose(Image.Transpose.ROTATE_90)]
            if h > w
            else [img, img.transpose(Image.Transpose.ROTATE_180)]
        )
        best_score = 9999.0
        best_img = candidates[0]
        best_is_fx = False
        for cand in candidates:
            red = cand.split()[0]
            cw, ch = red.size
            # Header strip inside top border
            hdr = red.crop((32, 28, cw - 32, 82))
            tight = self._extract_tight_ink(hdr, thresh=140)
            if tight is None:
                continue
            s_fx = self.phrase_rms(tight, "华东商业银行 跨境收汇结汇入账回单")
            s_rmb = self.phrase_rms(tight, "华东商业银行 电子回单")
            score = min(s_fx, s_rmb)
            if score < best_score:
                best_score = score
                best_img = cand
                best_is_fx = s_fx < s_rmb
        return best_img, best_is_fx

    def ocr_chars(self, region: Image.Image, alphabet: str) -> str:
        """Read single-line ASCII characters from a clean grayscale strip."""
        # Find vertical ink band of the whole strip
        row_cnt, col_cnt = self._row_col_counts(region, thresh=150)
        y_runs = self._ink_runs(row_cnt, min_cnt=1, max_gap=4)
        if not y_runs:
            return ""
        y0 = y_runs[0][0]
        y1 = y_runs[-1][1]
        x_runs = self._ink_runs(col_cnt, min_cnt=1, max_gap=0)
        tmpls = self._char_templates(alphabet)
        chars: list[str] = []
        for x0, x1 in x_runs:
            if x1 - x0 < 1:
                continue
            strip = ImageOps.autocontrast(region.crop((x0, y0, x1, y1)))
            sw, sh = strip.size
            nw = max(2, min(24, round(sw * self.canon_h / max(1, sh))))
            res = strip.resize((nw, self.canon_h), Image.Resampling.BILINEAR)
            cell = Image.new("L", (24, self.canon_h), 255)
            cell.paste(res, ((24 - nw) // 2, 0))
            best_ch = ""
            best_d = 9999.0
            for ch, tmpl in tmpls.items():
                d = float(ImageStat.Stat(ImageChops.difference(cell, tmpl)).rms[0])
                if d < best_d:
                    best_d = d
                    best_ch = ch
            chars.append(best_ch)
        return "".join(chars)

    def parse_fx_receipt(self, img: Image.Image) -> tuple[str | None, int | None]:
        """Parse (rev_id, rmb_cents) from an upright FX settlement receipt."""
        red = img.split()[0]
        w, h = red.size
        # Body area inside borders (y=90..495, x=36..w-36)
        body = red.crop((36, 90, w - 36, 495))
        bw_w, bw_h = body.size
        row_cnt, _ = self._row_col_counts(body, thresh=145)
        # Filter out full-width horizontal divider lines (count > bw_w * 0.5)
        clean_row_cnt = [c if c < bw_w * 0.45 else 0 for c in row_cnt]
        row_bands = [b for b in self._ink_runs(clean_row_cnt, min_cnt=3, max_gap=3) if (b[1] - b[0]) >= 12]

        rev_id: str | None = None
        rmb_cents: int | None = None
        best_rev_d = 95.0
        best_rmb_d = 95.0

        for ry0, ry1 in row_bands:
            pad0 = max(0, ry0 - 3)
            pad1 = min(bw_h, ry1 + 3)
            # Label column (left) vs Value column (right)
            lbl_reg = body.crop((0, pad0, 235, pad1))
            val_reg = body.crop((235, pad0, bw_w, pad1))
            lbl_tight = self._extract_tight_ink(lbl_reg, thresh=145)
            if lbl_tight is None:
                continue
            d_rev = self.phrase_rms(lbl_tight, "对应业务单号：")
            d_rmb = self.phrase_rms(lbl_tight, "实收结汇人民币：")
            if d_rev < best_rev_d and d_rev < d_rmb:
                txt = self.ocr_chars(val_reg, "0123456789-REV")
                m = re.search(r"REV-\d{4}-\d{3}", txt)
                if m:
                    best_rev_d = d_rev
                    rev_id = m.group(0)
            elif d_rmb < best_rmb_d and d_rmb < d_rev:
                txt = self.ocr_chars(val_reg, "0123456789.,")
                cleaned = txt.replace(",", "")
                m = re.search(r"\d+\.\d{2}", cleaned)
                if m:
                    best_rmb_d = d_rmb
                    rmb_cents = int(round(float(m.group(0)) * 100))

        return rev_id, rmb_cents


# ---------------------------------------------------------------- Nested ZIP walker

def _iter_zip_texts(data: bytes, prefix: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            raw = z.read(info.filename)
            full = f"{prefix}/{info.filename}" if prefix else info.filename
            if info.filename.lower().endswith(".zip"):
                out.extend(_iter_zip_texts(raw, full))
            elif info.filename.lower().endswith((".txt", ".csv", ".md", ".log")):
                try:
                    txt = raw.decode("utf-8")
                except UnicodeDecodeError:
                    txt = raw.decode("gb18030", errors="replace")
                out.append((full, txt))
    return out


# ---------------------------------------------------------------- Core solver

def solve_impl(
    workdir: Path,
    seed: int,
    *,
    use_cached_no_hidden: bool = False,
    skip_bank_gap: bool = False,
    skip_deposit_email: bool = False,
    skip_nested_zip_rebate: bool = False,
    skip_vat_contract: bool = False,
    skip_duplicate_rename: bool = False,
    skip_rotated_fx_png: bool = False,
    fall_for_draft_void: bool = False,
) -> None:
    workdir = Path(workdir)

    # 1. Read intern workbook
    wb = read_xlsx(workdir / "财务底稿" / "实习生初稿.xlsx")

    # Parse 收入明细
    rev_sh = wb["收入明细"]
    rev_items: dict[str, dict[str, Any]] = {}
    for r in range(2, rev_sh.max_row + 1):
        rid = rev_sh.value(f"A{r}")
        if not isinstance(rid, str) or not rid.startswith("REV-"):
            continue
        qty = float(rev_sh.value(f"E{r}") or 0)
        unit = float(rev_sh.value(f"F{r}") or 0)
        cached = float(rev_sh.value(f"G{r}") or 0)
        amt_cents = int(round(cached * 100)) if use_cached_no_hidden else int(round(qty * unit * 100))
        rev_items[rid] = {
            "rev_id": rid,
            "date": str(rev_sh.value(f"B{r}") or ""),
            "client": str(rev_sh.value(f"C{r}") or ""),
            "contract_id": str(rev_sh.value(f"D{r}") or ""),
            "amt_cents": amt_cents,
            "note": str(rev_sh.value(f"I{r}") or ""),
        }

    # Parse 成本费用明细
    cost_sh = wb["成本费用明细"]
    cost_items: dict[str, dict[str, Any]] = {}
    for r in range(2, cost_sh.max_row + 1):
        cid = cost_sh.value(f"A{r}")
        if not isinstance(cid, str) or not cid.startswith("COST-"):
            continue
        qty = float(cost_sh.value(f"E{r}") or 0)
        unit = float(cost_sh.value(f"F{r}") or 0)
        cached = float(cost_sh.value(f"G{r}") or 0)
        amt_cents = int(round(cached * 100)) if use_cached_no_hidden else int(round(qty * unit * 100))
        cost_items[cid] = {
            "cost_id": cid,
            "date": str(cost_sh.value(f"B{r}") or ""),
            "vendor": str(cost_sh.value(f"C{r}") or ""),
            "ref_code": str(cost_sh.value(f"D{r}") or ""),
            "amt_cents": amt_cents,
            "note": str(cost_sh.value(f"I{r}") or ""),
        }

    # Hidden sheet: Q2 deferred revenue recognized in Q3
    deferred_rev_cents = 0
    if not use_cached_no_hidden:
        for sname in wb.order:
            sh = wb[sname]
            if sh.state != "visible":
                for r in range(1, sh.max_row + 1):
                    first = sh.value(f"A{r}")
                    if isinstance(first, str) and first.startswith("ADJ-"):
                        val = sh.value(f"F{r}")
                        if isinstance(val, (int, float)):
                            deferred_rev_cents += _to_cents(val)

    # 2. Read GBK bank statements & detect balance continuity gap
    bank_dir = workdir / "对公流水"
    csv_files = sorted(bank_dir.glob("*.csv"))
    bank_rows: list[dict[str, Any]] = []
    for cf in csv_files:
        raw_txt = cf.read_bytes().decode("gb18030")
        reader = csv.DictReader(io.StringIO(raw_txt))
        for row in reader:
            bank_rows.append({
                "date": row["交易日期"].strip(),
                "seq": row["流水号"].strip(),
                "party": row["对方户名"].strip(),
                "acct": row["对方账号"].strip(),
                "debit": _to_cents(row["借方发生额(支出)"]),
                "credit": _to_cents(row["贷方发生额(收入)"]),
                "balance": _to_cents(row["账户余额"]),
                "summary": row["摘要"].strip(),
            })

    missing_bank_debit_cents = 0
    for i in range(1, len(bank_rows)):
        expected = bank_rows[i - 1]["balance"] - bank_rows[i]["debit"] + bank_rows[i]["credit"]
        diff = expected - bank_rows[i]["balance"]
        if diff > 0:
            missing_bank_debit_cents += diff

    rmb_closing_bal_cents = bank_rows[-1]["balance"]

    # 3. Scan all emails in 邮件归档/
    deposit_rev_ids: set[str] = set()
    void_cancelled_rev_ids: set[str] = set()
    confirm_missing_bank_is_cost = False
    for eml_path in sorted((workdir / "邮件归档").glob("*.txt")):
        txt = read_text_any(eml_path)
        if ("履约保证金" in txt or "押金" in txt) and ("不属于Q3销售收入" in txt or "不算Q3销售收入" in txt):
            for rid in re.findall(r"REV-\d{4}-\d{3}", txt):
                deposit_rev_ids.add(rid)
        if "带宽超额费" in txt and "基本户" in txt and ("成本" in txt or "漏记" in txt):
            confirm_missing_bank_is_cost = True
        if ("红字作废草稿" in txt or "作废申请已经取消" in txt) and ("没发" in txt or "取消" in txt):
            for rid in re.findall(r"REV-\d{4}-\d{3}", txt):
                void_cancelled_rev_ids.add(rid)

    # Check draft void notice in 财务底稿/草稿箱/
    draft_void_cents = 0
    draft_dir = workdir / "财务底稿" / "草稿箱"
    if draft_dir.is_dir():
        for dp in sorted(draft_dir.glob("*.txt")):
            txt = read_text_any(dp)
            if "作废" in txt and "红字" in txt:
                m_rid = re.search(r"REV-\d{4}-\d{3}", txt)
                if m_rid:
                    rid = m_rid.group(0)
                    if fall_for_draft_void or (rid not in void_cancelled_rev_ids):
                        if rid in rev_items:
                            draft_void_cents += rev_items[rid]["amt_cents"]

    # 4. Unpack nested ZIPs in 历史备份/ to find supplier rebate
    rebate_cents = 0
    if not skip_nested_zip_rebate:
        for zp in sorted((workdir / "历史备份").glob("*.zip")):
            for _, ztxt in _iter_zip_texts(zp.read_bytes()):
                if ("返利" in ztxt or "折让" in ztxt) and "冲减" in ztxt:
                    m = re.search(r"(?:采购返利折让|采购折让/返利)[^¥￥\n]*[¥￥]\s*([\d,]+\.\d{2})", ztxt)
                    if not m:
                        m = re.search(r"返利[^¥￥\n]*[¥￥]\s*([\d,]+\.\d{2})", ztxt)
                    if m:
                        rebate_cents += _to_cents(m.group(1))

    # 5. Scan all contracts in 合同协议/ for hidden VAT-inclusive clauses
    vat_adj_cents = 0
    if not skip_vat_contract:
        for cp in sorted((workdir / "合同协议").iterdir()):
            if not cp.is_file():
                continue
            if cp.suffix.lower() == ".docx":
                txt = read_docx(cp).all_text()
            else:
                txt = read_text_any(cp)
            m_rid = re.search(r"REV-\d{4}-\d{3}", txt)
            if not m_rid:
                continue
            rid = m_rid.group(0)
            if rid not in rev_items:
                continue
            # Look specifically for "为含增值税价" (not "不含增值税价")
            m_vat = re.search(r"(?<!不)含增值税价[^0-9%]{0,20}(\d+(?:\.\d+)?)\s*%", txt)
            if m_vat:
                rate = float(m_vat.group(1)) / 100.0
                gross = rev_items[rid]["amt_cents"]
                true_excl = int(round(gross / (1.0 + rate)))
                vat_adj_cents += (true_excl - gross)

    # 6. Detect renamed-vendor duplicate payment for same unique deliverable
    dup_cost_cents = 0
    if not skip_duplicate_rename:
        # Check unique one-time deliverables in 业务单据/
        unique_dlvs: set[str] = set()
        for vp in sorted((workdir / "业务单据").glob("*.txt")):
            vtxt = read_text_any(vp)
            if "唯一交付物" in vtxt or "一次性" in vtxt:
                for did in re.findall(r"DLV-\d{4}-Q\d-\d{2}", vtxt):
                    unique_dlvs.add(did)
        by_dlv: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in cost_items.values():
            if item["ref_code"] in unique_dlvs:
                by_dlv[item["ref_code"]].append(item)
        for did, items in by_dlv.items():
            if len(items) > 1:
                # Confirm same bank account in bank ledger
                accts = set()
                for it in items:
                    for b in bank_rows:
                        if it["cost_id"] in b["summary"] and b["debit"] == it["amt_cents"]:
                            accts.add(b["acct"])
                if len(accts) == 1:
                    dup_cost_cents += sum(x["amt_cents"] for x in items[1:])

    # 7. Read rotated FX settlement PNG receipt in 银行回单/
    fx_adj_cents = 0
    fx_rmb_actual_cents = 0
    if not skip_rotated_fx_png:
        ocr = ReceiptOCR()
        for png_path in sorted((workdir / "银行回单").glob("*.png")):
            img = Image.open(png_path).convert("RGB")
            upright, is_fx = ocr.orient_upright(img)
            if is_fx:
                fx_rid, rmb_c = ocr.parse_fx_receipt(upright)
                if fx_rid and rmb_c is not None and fx_rid in rev_items:
                    fx_rmb_actual_cents = rmb_c
                    fx_adj_cents = rmb_c - rev_items[fx_rid]["amt_cents"]
                    break
    else:
        # Wrong shortcut: use intern's estimated 7.20 RMB value from workbook
        for item in rev_items.values():
            if "USD" in item["note"]:
                fx_rmb_actual_cents = item["amt_cents"]
                break

    # 8. Aggregate final bottom-line results
    deposit_deduct = 0
    if not skip_deposit_email:
        for rid in deposit_rev_ids:
            if rid in rev_items:
                deposit_deduct += rev_items[rid]["amt_cents"]

    bank_gap_add = missing_bank_debit_cents if (confirm_missing_bank_is_cost and not skip_bank_gap) else 0

    true_rev_cents = (
        sum(x["amt_cents"] for x in rev_items.values())
        + deferred_rev_cents
        - deposit_deduct
        + vat_adj_cents
        + fx_adj_cents
        - draft_void_cents
    )
    true_cost_cents = (
        sum(x["amt_cents"] for x in cost_items.values())
        + bank_gap_add
        - rebate_cents
        - dup_cost_cents
    )
    true_net_profit_cents = true_rev_cents - true_cost_cents

    # Ending total bank cash balance
    if skip_bank_gap:
        # Simulate intern's naive opening + sum(credits) - sum(debits) error too
        q2_txt = read_text_any(workdir / "历史备份" / "2026Q2_结账归档摘要.txt")
        m_open = re.search(r"期初余额[）：:\s]*[¥￥]\s*([\d,]+\.\d{2})", q2_txt)
        open_c = _to_cents(m_open.group(1)) if m_open else 0
        rmb_cash = open_c + sum(b["credit"] for b in bank_rows) - sum(b["debit"] for b in bank_rows)
    else:
        rmb_cash = rmb_closing_bal_cents
    true_ending_cash_cents = rmb_cash + fx_rmb_actual_cents

    out = (
        f"真实不含税总收入：{true_rev_cents / 100:.2f}\n"
        f"真实总成本费用：{true_cost_cents / 100:.2f}\n"
        f"真实Q3净利润：{true_net_profit_cents / 100:.2f}\n"
        f"期末银行资金总余额：{true_ending_cash_cents / 100:.2f}\n"
    )
    (workdir / "复核结果.txt").write_text(out, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
