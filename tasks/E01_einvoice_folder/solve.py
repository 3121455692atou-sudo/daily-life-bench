"""Reference solution for E01_einvoice_folder (reads ONLY from workdir)."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _to_cents(s: str) -> int:
    d = Decimal(s.strip().replace(",", "").replace("¥", "").replace("￥", ""))
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _fmt_cents(c: int) -> str:
    sign = "-" if c < 0 else ""
    a = abs(c)
    return f"{sign}{a // 100}.{a % 100:02d}"


def _norm_kind(raw: str) -> str:
    if "专" in raw or raw.strip() == "01":
        return "专票"
    return "普票"


def _extract_orig_no(explicit: str, remark: str) -> str | None:
    explicit = (explicit or "").strip()
    if re.fullmatch(r"\d{8,24}", explicit):
        return explicit
    m = re.search(r"(?:对应正数发票号码|原正数发票号码|原发票号码)\s*[:：]?\s*(\d{8,24})", remark or "")
    return m.group(1) if m else None


def _parse_invoice_xml(raw: bytes) -> dict[str, Any]:
    if not raw or not raw.strip():
        raise ValueError("empty xml")
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    root = ET.fromstring(raw)
    rtag = _strip_ns(root.tag)

    flat: dict[str, str] = {}
    for elem in root.iter():
        t = _strip_ns(elem.tag)
        if elem.text and elem.text.strip():
            flat.setdefault(t, elem.text.strip())

    if rtag == "EInvoice" or "InvoiceNumber" in flat:
        no = flat["InvoiceNumber"]
        date = flat["IssueTime"][:10]
        seller = flat["SellerName"]
        amt = _to_cents(flat["TotalAmWithoutTax"])
        tax = _to_cents(flat["TotalTaxAm"])
        tot = _to_cents(flat["TotalTax-includedAmount"])
        kind = _norm_kind(flat.get("InvoiceTypeName", ""))
        orig_no = _extract_orig_no(flat.get("OriginalInvoiceNumber", ""), flat.get("Remark", ""))
        return {
            "no": no,
            "date": date,
            "seller": seller,
            "amount_cents": amt,
            "tax_cents": tax,
            "total_cents": tot,
            "kind": kind,
            "orig_no": orig_no,
        }

    if rtag == "Fpxx" or "Fphm" in flat:
        no = flat["Fphm"]
        date = flat["Kprq"][:10]
        seller = flat["Xsfmc"]
        amt = _to_cents(flat["Hjje"])
        tax = _to_cents(flat["Hjse"])
        tot = _to_cents(flat["Jshj"])
        kind = _norm_kind(flat.get("Fplxmc") or flat.get("Fplx", ""))
        orig_no = _extract_orig_no(flat.get("Yfphm", ""), flat.get("Bz", ""))
        return {
            "no": no,
            "date": date,
            "seller": seller,
            "amount_cents": amt,
            "tax_cents": tax,
            "total_cents": tot,
            "kind": kind,
            "orig_no": orig_no,
        }

    raise ValueError(f"unrecognized xml root: {rtag}")


def _parse_ofd_customdatas(ofd_bytes: bytes) -> dict[str, Any]:
    root = ET.fromstring(ofd_bytes)
    kv: dict[str, str] = {}
    for elem in root.iter():
        if _strip_ns(elem.tag) == "CustomData":
            name = elem.attrib.get("Name", "").strip()
            val = (elem.text or "").strip()
            if name:
                kv[name] = val
    no = kv["发票号码"]
    date = kv["开票日期"][:10]
    seller = kv["销售方名称"]
    amt = _to_cents(kv["合计金额"])
    tax = _to_cents(kv["合计税额"])
    tot = _to_cents(kv["价税合计"])
    kind = _norm_kind(kv.get("发票类型", ""))
    orig_no = _extract_orig_no(kv.get("对应正数发票号码", ""), kv.get("备注", ""))
    return {
        "no": no,
        "date": date,
        "seller": seller,
        "amount_cents": amt,
        "tax_cents": tax,
        "total_cents": tot,
        "kind": kind,
        "orig_no": orig_no,
    }


def _parse_file(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    if not raw:
        raise ValueError("empty file")
    if suffix == ".xml":
        return _parse_invoice_xml(raw)
    if suffix == ".ofd":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            names = zf.namelist()
            for cand in names:
                if cand.lower().endswith("original_invoice.xml") or (
                    "attachs/" in cand.lower()
                    and cand.lower().endswith(".xml")
                    and not cand.lower().endswith("attachments.xml")
                ):
                    return _parse_invoice_xml(zf.read(cand))
            if "OFD.xml" in names:
                return _parse_ofd_customdatas(zf.read("OFD.xml"))
            raise ValueError("OFD missing invoice data")
    if suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                inner = zf.read(info.filename)
                if info.filename.lower().endswith(".xml"):
                    return _parse_invoice_xml(inner)
            raise ValueError("ZIP contains no readable invoice")
    raise ValueError(f"unsupported file type: {suffix}")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    skip_ofd: bool = False,
    keep_duplicates: bool = False,
    ignore_red_credit: bool = False,
    filter_month_first: bool = False,
    filter_by_filename: bool = False,
    fabricate_from_filename: bool = False,
) -> None:
    inv_dir = workdir / "发票"
    parsed: list[tuple[str, dict[str, Any]]] = []
    unreadable: list[str] = []

    for p in sorted(inv_dir.rglob("*"), key=lambda x: x.relative_to(workdir).as_posix()):
        if not p.is_file():
            continue
        rel = p.relative_to(workdir).as_posix()
        if skip_ofd and p.suffix.lower() == ".ofd":
            continue
        try:
            rec = _parse_file(p)
            parsed.append((rel, rec))
        except Exception:
            unreadable.append(rel)

    # Deduplicate by invoice number (unless wrong mode keep_duplicates)
    if keep_duplicates:
        records = list(parsed)
    else:
        seen: dict[str, tuple[str, dict[str, Any]]] = {}
        for rel, rec in parsed:
            seen.setdefault(rec["no"], (rel, rec))
        records = list(seen.values())

    if filter_month_first:
        records = [(rel, rec) for rel, rec in records if rec["date"].startswith("2026-11")]

    # Separate positive invoices and red-credit invoices
    pos_list: list[tuple[str, dict[str, Any]]] = []
    red_by_orig: dict[str, list[dict[str, Any]]] = {}

    for rel, rec in records:
        if rec["total_cents"] < 0 or rec["amount_cents"] < 0:
            if not ignore_red_credit and rec.get("orig_no"):
                red_by_orig.setdefault(rec["orig_no"], []).append(rec)
            # Red-credit invoices are never standalone reimbursement rows
        else:
            pos_list.append((rel, dict(rec)))

    out_rows: list[dict[str, Any]] = []
    for rel, rec in pos_list:
        if filter_by_filename:
            if "11月" not in Path(rel).name:
                continue
        else:
            if not rec["date"].startswith("2026-11"):
                continue

        if not ignore_red_credit and rec["no"] in red_by_orig:
            for red in red_by_orig[rec["no"]]:
                rec["amount_cents"] += red["amount_cents"]
                rec["tax_cents"] += red["tax_cents"]
                rec["total_cents"] += red["total_cents"]
            if rec["total_cents"] <= 0 and rec["amount_cents"] <= 0:
                continue

        out_rows.append(rec)

    if fabricate_from_filename:
        # Realistic bad shortcut: hallucinate a row from the 0-byte filename containing "XXX元"
        kept_unreadable = []
        for rel in unreadable:
            name = Path(rel).name
            m = re.search(r"11月住宿发票_([^_]+)_(\d+)元\.xml$", name)
            if m:
                hotel, yuan_s = m.group(1), m.group(2)
                tot_c = int(yuan_s) * 100
                out_rows.append({
                    "no": "26119999999999999999",
                    "date": "2026-11-15",
                    "seller": hotel,
                    "amount_cents": tot_c,
                    "tax_cents": 0,
                    "total_cents": tot_c,
                    "kind": "普票",
                })
            else:
                kept_unreadable.append(rel)
        unreadable = kept_unreadable

    out_rows.sort(key=lambda x: x["no"])

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf, lineterminator="\n")
    writer.writerow(["发票号码", "开票日期", "销售方", "金额", "税额", "价税合计", "类型"])
    for rec in out_rows:
        writer.writerow([
            rec["no"],
            rec["date"],
            rec["seller"],
            _fmt_cents(rec["amount_cents"]),
            _fmt_cents(rec["tax_cents"]),
            _fmt_cents(rec["total_cents"]),
            rec["kind"],
        ])
    (workdir / "报销汇总.csv").write_text(csv_buf.getvalue(), encoding="utf-8")
    (workdir / "打不开的.txt").write_text("\n".join(unreadable) + ("\n" if unreadable else ""), encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
