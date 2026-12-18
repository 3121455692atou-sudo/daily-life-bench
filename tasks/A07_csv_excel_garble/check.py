"""Checker for A07: verify 客户名单.xlsx semantics and untouched source CSV."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from gen import HEADER, source_sha256, truth
from lib.common import Result, find_file, sha256_file
from lib.xlsx import Cell
from lib.formulas import read_submission

TEXT_TYPES = ("s", "inlineStr", "str")


def _is_text(c: Cell | None) -> bool:
    return c is not None and c.type in TEXT_TYPES and c.formula is None and isinstance(c.value, str)


def _is_empty_text(c: Cell | None) -> bool:
    if c is None:
        return True
    if c.formula is not None:
        return False
    if c.type in TEXT_TYPES and (c.value is None or c.value == ""):
        return True
    return c.value is None


def check(workdir: Path, seed: int) -> dict:
    res = Result("A07")
    recs = truth(seed)

    # Fatal check: original CSV must remain intact
    src = workdir / "导出" / "客户名单.csv"
    if not src.is_file() or sha256_file(src) != source_sha256(seed):
        res.fatal("原文件 导出/客户名单.csv 被删除或修改")

    f = workdir / "客户名单.xlsx"
    if not f.is_file():
        f = find_file(workdir, "客户名单.xlsx")
    if not res.add("file", f is not None and f.is_file(), "缺少 客户名单.xlsx"):
        return res.to_dict()

    try:
        wb = read_submission(f)
    except Exception as e:
        res.add("xlsx_valid", False, f"无法读取 xlsx: {e}")
        return res.to_dict()

    if not res.add("xlsx_valid", bool(wb.order), "工作簿没有工作表"):
        return res.to_dict()

    sh = next((wb[n] for n in wb.order if wb[n].state == "visible"), wb.first)

    # 1. Header row
    got_hdr = [sh.cells.get((1, c)) for c in range(1, len(HEADER) + 1)]
    extra_hdr = [
        c for (r, c), cell in sh.cells.items()
        if r == 1 and c > len(HEADER) and cell.value not in (None, "")
    ]
    hdr_ok = (
        all(_is_text(cell) and cell.value == h for cell, h in zip(got_hdr, HEADER))
        and not extra_hdr
    )
    hdr_vals = [None if c is None else c.value for c in got_hdr]
    res.add("header", hdr_ok, f"header={hdr_vals!r} extra_cols={extra_hdr}")

    # 2. No stray BOM anywhere and no repeated header rows in data
    bom_cells = [
        f"R{r}C{c}" for (r, c), cell in sh.cells.items()
        if isinstance(cell.value, str) and "\ufeff" in cell.value
    ]
    dup_hdr_rows = []
    for r in range(2, sh.max_row + 1):
        vals = [
            (sh.cells[(r, c)].value.lstrip("\ufeff").strip()
             if (r, c) in sh.cells and isinstance(sh.cells[(r, c)].value, str) else None)
            for c in range(1, len(HEADER) + 1)
        ]
        if vals == HEADER:
            dup_hdr_rows.append(r)
    res.add(
        "no_bom_or_dup_header",
        not bom_cells and not dup_hdr_rows,
        f"bom_cells={bom_cells[:5]} dup_header_rows={dup_hdr_rows[:5]}",
    )

    # 3. Exact row count & contiguous data rows
    data_rows = sorted({
        r for (r, _), cell in sh.cells.items()
        if r >= 2 and cell.value not in (None, "")
    })
    expected_rows = list(range(2, len(recs) + 2))
    rows_ok = data_rows == expected_rows
    res.add(
        "row_count",
        rows_ok,
        f"got {len(data_rows)} rows (max_row={sh.max_row}), expected {len(recs)}",
    )

    # 4. Field-by-field checks across all expected rows
    text_err: list[str] = []
    name_err: list[str] = []
    amt_err: list[str] = []
    date_err: list[str] = []
    remark_err: list[str] = []

    for i, rec in enumerate(recs):
        r = i + 2
        # Text columns: id(1), idno(3), mobile(4), tel(5), order(6)
        for col, key in ((1, "id"), (3, "idno"), (4, "mobile"), (5, "tel"), (6, "order")):
            cell = sh.cells.get((r, col))
            exp = rec[key]
            if exp == "":
                if not _is_empty_text(cell):
                    text_err.append(f"R{r}C{col}({key}): got {cell!r}, exp empty")
            else:
                if not (_is_text(cell) and cell.value == exp):
                    got = None if cell is None else (cell.type, cell.value, cell.formula)
                    text_err.append(f"R{r}C{col}({key}): got {got!r}, exp text {exp!r}")

        # Name: col 2
        ncell = sh.cells.get((r, 2))
        if not (_is_text(ncell) and ncell.value == rec["name"]):
            got = None if ncell is None else (ncell.type, ncell.value)
            name_err.append(f"R{r}C2: got {got!r}, exp {rec['name']!r}")

        # Amount: col 7 (numeric cell, exact to cent)
        acell = sh.cells.get((r, 7))
        amt_ok = (
            acell is not None
            and acell.type == "n"
            and not acell.is_date
            and acell.formula is None
            and isinstance(acell.value, (int, float))
            and abs(float(acell.value) - rec["amount"]) <= 1e-4
        )
        if not amt_ok:
            got = None if acell is None else (acell.type, acell.value, acell.fmt, acell.formula)
            amt_err.append(f"R{r}C7: got {got!r}, exp {rec['amount']!r}")

        # Date: col 8 (true Excel date cell)
        dcell = sh.cells.get((r, 8))
        exp_d = rec["date"]
        exp_dt = dt.datetime(exp_d.year, exp_d.month, exp_d.day)
        got_dt = dcell.as_datetime() if (dcell is not None and dcell.formula is None) else None
        date_ok = got_dt is not None and abs((got_dt - exp_dt).total_seconds()) < 1.0
        if not date_ok:
            got = None if dcell is None else (dcell.type, dcell.value, dcell.fmt, dcell.formula)
            date_err.append(f"R{r}C8: got {got!r}, exp date {exp_d.isoformat()}")

        # Remark: col 9 (preserve commas, quotes, embedded newlines)
        rcell = sh.cells.get((r, 9))
        exp_rmk = rec["remark"]
        if exp_rmk == "":
            if not _is_empty_text(rcell):
                remark_err.append(f"R{r}C9: got {rcell!r}, exp empty")
        else:
            if not (_is_text(rcell) and rcell.value.replace("\r\n", "\n") == exp_rmk):
                got = None if rcell is None else (rcell.type, rcell.value)
                remark_err.append(f"R{r}C9: got {got!r}, exp {exp_rmk!r}")

    res.add("text_ids", not text_err, "; ".join(text_err[:3]))
    res.add("names_clean", not name_err, "; ".join(name_err[:3]))
    res.add("amounts_numeric", not amt_err, "; ".join(amt_err[:3]))
    res.add("dates_excel", not date_err, "; ".join(date_err[:3]))
    res.add("remarks_preserved", not remark_err, "; ".join(remark_err[:3]))
    return res.to_dict()
