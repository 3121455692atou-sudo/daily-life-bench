"""Reference solution for A07: works solely from files inside workdir."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from pathlib import Path

from lib.xlsx import C, Sheet, write_xlsx

HEADER = ["客户编号", "姓名", "身份证号", "手机", "固话", "订单号", "金额", "下单日期", "备注"]
EXCEL_WRAP_RE = re.compile(r'^="([^"]*)"$')
CN_DATE_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$")
SLASH_DATE_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
DASH_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
COMPACT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


def _decode_mixed(raw: bytes, utf8_only_replace: bool = False, strip_mid_bom: bool = True) -> str:
    if utf8_only_replace:
        text = raw.decode("utf-8", errors="replace")
        return text.lstrip("\ufeff") if not strip_mid_bom else text.replace("\ufeff", "")
    parts: list[str] = []
    for idx, line in enumerate(raw.splitlines(keepends=True)):
        try:
            s = line.decode("utf-8")
        except UnicodeDecodeError:
            s = line.decode("gb18030")
        if idx == 0:
            s = s.lstrip("\ufeff")
        elif strip_mid_bom:
            s = s.replace("\ufeff", "")
        parts.append(s)
    return "".join(parts)


def _unwrap_excel(s: str) -> str:
    m = EXCEL_WRAP_RE.match(s)
    return m.group(1) if m else s


def _parse_amount(s: str) -> float:
    cleaned = s.replace(",", "").replace("￥", "").replace("¥", "").replace("\u3000", "").strip()
    return round(float(cleaned), 2)


def _parse_date(s: str) -> dt.date:
    s = s.strip()
    for pat in (DASH_DATE_RE, SLASH_DATE_RE, CN_DATE_RE, COMPACT_DATE_RE):
        m = pat.match(s)
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    raise ValueError(f"Unrecognized date: {s!r}")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    utf8_only_replace: bool = False,
    numbers_not_text: bool = False,
    split_lines_naive: bool = False,
    keep_mid_bom: bool = False,
    keep_dup_header: bool = False,
    dates_as_text: bool = False,
    keep_excel_wrap: bool = False,
    overwrite_source: bool = False,
) -> None:
    src = workdir / "导出" / "客户名单.csv"
    raw = src.read_bytes()
    text = _decode_mixed(
        raw,
        utf8_only_replace=utf8_only_replace,
        strip_mid_bom=not keep_mid_bom,
    )

    if split_lines_naive:
        parsed_rows = [line.split(",") for line in text.splitlines() if line]
    else:
        parsed_rows = list(csv.reader(io.StringIO(text, newline="")))

    header = [c.strip() for c in parsed_rows[0]] if parsed_rows else HEADER
    out_rows: list[list] = [[C(h, bold=True) for h in HEADER]]

    lenient_fallback = utf8_only_replace or split_lines_naive or keep_dup_header
    for row in parsed_rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        if not keep_dup_header and [c.lstrip("\ufeff").strip() for c in row[:len(HEADER)]] == HEADER:
            continue
        if len(row) < len(HEADER):
            if lenient_fallback:
                out_rows.append([C(cell, text=True) for cell in row])
                continue
            raise ValueError(f"Short row: {row!r}")

        cid, name, idno, mobile, tel, order, amt_s, date_s, remark = row[:len(HEADER)]
        if not keep_excel_wrap:
            idno = _unwrap_excel(idno)
            order = _unwrap_excel(order)

        try:
            amt = _parse_amount(amt_s)
            c_amt = C(amt, fmt="0.00")
        except ValueError:
            if not lenient_fallback:
                raise
            c_amt = C(amt_s, text=True)

        try:
            day = _parse_date(date_s)
            c_date = C(day.isoformat(), text=True, fmt="@") if dates_as_text else C(day, fmt="yyyy-mm-dd")
        except ValueError:
            if not lenient_fallback:
                raise
            c_date = C(date_s, text=True)

        if numbers_not_text:
            c_id = C(int(cid)) if cid.isdigit() else C(cid, text=True, fmt="@")
            c_idno = C(int(idno)) if idno.isdigit() else C(idno, text=True, fmt="@")
            c_mob = C(int(mobile)) if mobile.isdigit() else C(mobile, text=True, fmt="@")
            c_ord = C(int(order)) if order.isdigit() else C(order, text=True, fmt="@")
        else:
            c_id = C(cid, text=True, fmt="@")
            c_idno = C(idno, text=True, fmt="@")
            c_mob = C(mobile, text=True, fmt="@")
            c_ord = C(order, text=True, fmt="@")

        c_tel = C(tel, text=True, fmt="@") if tel else None
        c_rmk = C(remark, text=True) if remark else None

        out_rows.append([
            c_id,
            C(name, text=True),
            c_idno,
            c_mob,
            c_tel,
            c_ord,
            c_amt,
            c_date,
            c_rmk,
        ])

    sh = Sheet(
        name="客户名单",
        rows=out_rows,
        col_widths={"A": 12, "B": 14, "C": 22, "D": 15, "E": 18, "F": 24, "G": 14, "H": 14, "I": 30},
    )
    write_xlsx(workdir / "客户名单.xlsx", [sh])

    if overwrite_source:
        src.write_text(text, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
