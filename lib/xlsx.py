"""Minimal .xlsx writer and reader (standard library only).

Writer: enough for realistic task inputs — shared strings, numbers, booleans, dates,
formulas with cached values, number formats ("@" text, dates, "0.00"), bold,
merged cells, hidden rows, hidden sheets, column widths.

Reader: reads files produced by Excel / openpyxl / LibreOffice / this writer —
shared strings (incl. rich text), inline strings, formula strings, booleans,
errors, number formats, merged cells, hidden rows and sheet state.
"""
from __future__ import annotations

import datetime as _dt
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_M = "{%s}" % NS["m"]
_R = "{%s}" % NS["r"]

EPOCH = _dt.datetime(1899, 12, 30)

BUILTIN_FMT = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%",
    11: "0.00E+00", 12: "# ?/?", 13: "# ??/??", 14: "m/d/yy", 15: "d-mmm-yy", 16: "d-mmm",
    17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss",
    22: "m/d/yy h:mm", 37: "#,##0 ;(#,##0)", 38: "#,##0 ;[Red](#,##0)", 39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mmss.0", 48: "##0.0E+0", 49: "@",
}


# ---------------------------------------------------------------- refs

def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def ref_to_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)", ref.strip())
    if not m:
        raise ValueError(ref)
    return int(m.group(2)), col_index(m.group(1))


def rc_to_ref(r: int, c: int) -> str:
    return f"{col_letter(c)}{r}"


def to_serial(v: _dt.date | _dt.datetime) -> float:
    if not isinstance(v, _dt.datetime):
        v = _dt.datetime(v.year, v.month, v.day)
    if v.tzinfo is not None:
        v = v.replace(tzinfo=None)
    d = v - EPOCH
    return d.days + d.seconds / 86400 + d.microseconds / 86400e6


def from_serial(x: float) -> _dt.datetime:
    return EPOCH + _dt.timedelta(days=float(x))


def is_date_format(code: str | None) -> bool:
    if not code:
        return False
    c = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
    return bool(re.search(r"[ymdhs]", c)) and "general" not in c


# ---------------------------------------------------------------- writer

@dataclass
class C:
    """A rich cell for the writer. Plain Python values are also accepted in rows."""
    v: Any = None
    f: str | None = None        # formula without leading "="
    fmt: str | None = None      # number format code
    bold: bool = False
    text: bool = False          # force string type even if v looks numeric


@dataclass
class Sheet:
    name: str
    rows: list[list[Any]] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    hidden_rows: set[int] = field(default_factory=set)   # 1-based row numbers
    hidden: bool = False
    col_widths: dict[str, float] = field(default_factory=dict)
    autofilter: str | None = None


class _Styles:
    def __init__(self) -> None:
        self.custom: dict[str, int] = {}
        self.xfs: list[tuple[int, int]] = [(0, 0)]   # (numFmtId, fontId)

    def fmt_id(self, code: str | None) -> int:
        if code is None or code == "General":
            return 0
        for k, v in BUILTIN_FMT.items():
            if v == code:
                return k
        if code not in self.custom:
            self.custom[code] = 164 + len(self.custom)
        return self.custom[code]

    def xf(self, code: str | None, bold: bool) -> int:
        key = (self.fmt_id(code), 1 if bold else 0)
        if key not in self.xfs:
            self.xfs.append(key)
        return self.xfs.index(key)

    def xml(self) -> str:
        nf = "".join(f'<numFmt numFmtId="{i}" formatCode="{escape(c, {chr(34): "&quot;"})}"/>'
                     for c, i in self.custom.items())
        nfs = f'<numFmts count="{len(self.custom)}">{nf}</numFmts>' if self.custom else ""
        anf, afn = ' applyNumberFormat="1"', ' applyFont="1"'
        xfs = "".join(
            f'<xf numFmtId="{n}" fontId="{f}" fillId="0" borderId="0" xfId="0"'
            f'{anf if n else ""}{afn if f else ""}/>'
            for n, f in self.xfs)
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<styleSheet xmlns="{NS["m"]}">{nfs}'
            '<fonts count="2"><font><sz val="11"/><name val="等线"/><family val="2"/><charset val="134"/></font>'
            '<font><b/><sz val="11"/><name val="等线"/><family val="2"/><charset val="134"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            f'<cellXfs count="{len(self.xfs)}">{xfs}</cellXfs>'
            '<cellStyles count="1"><cellStyle name="常规" xfId="0" builtinId="0"/></cellStyles>'
            '</styleSheet>')


def write_xlsx(path: str | Path, sheets: list[Sheet]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    styles = _Styles()
    sst: list[str] = []
    sst_idx: dict[str, int] = {}

    def s_index(s: str) -> int:
        if s not in sst_idx:
            sst_idx[s] = len(sst)
            sst.append(s)
        return sst_idx[s]

    sheet_xml = []
    for sh in sheets:
        rows_xml = []
        max_c = 1
        for ri, row in enumerate(sh.rows, start=1):
            cells = []
            for ci, raw in enumerate(row, start=1):
                cell = raw if isinstance(raw, C) else C(v=raw)
                if cell.v is None and cell.f is None and not cell.bold and cell.fmt is None:
                    continue
                max_c = max(max_c, ci)
                ref = rc_to_ref(ri, ci)
                v = cell.v
                fmt = cell.fmt
                if isinstance(v, (_dt.date, _dt.datetime)):
                    fmt = fmt or ("yyyy-mm-dd hh:mm:ss" if isinstance(v, _dt.datetime) else "yyyy-mm-dd")
                    v = to_serial(v)
                s = styles.xf(fmt, cell.bold)
                sattr = f' s="{s}"' if s else ""
                fxml = f"<f>{escape(cell.f)}</f>" if cell.f is not None else ""
                if v is None:
                    cells.append(f'<c r="{ref}"{sattr}>{fxml}</c>')
                elif isinstance(v, bool):
                    cells.append(f'<c r="{ref}"{sattr} t="b">{fxml}<v>{int(v)}</v></c>')
                elif isinstance(v, (int, float)) and not cell.text:
                    cells.append(f'<c r="{ref}"{sattr}>{fxml}<v>{repr(float(v)) if isinstance(v, float) else v}</v></c>')
                else:
                    sv = str(v)
                    if cell.f is not None:
                        cells.append(f'<c r="{ref}"{sattr} t="str">{fxml}<v>{escape(sv)}</v></c>')
                    else:
                        cells.append(f'<c r="{ref}"{sattr} t="s"><v>{s_index(sv)}</v></c>')
            hid = ' hidden="1"' if ri in sh.hidden_rows else ""
            if cells or hid:
                rows_xml.append(f'<row r="{ri}"{hid}>{"".join(cells)}</row>')
        # hidden rows beyond data
        for hr in sorted(h for h in sh.hidden_rows if h > len(sh.rows)):
            rows_xml.append(f'<row r="{hr}" hidden="1"/>')
        dim = f"A1:{rc_to_ref(max(1, len(sh.rows)), max_c)}"
        cols = ""
        if sh.col_widths:
            cols = "<cols>" + "".join(
                f'<col min="{col_index(k)}" max="{col_index(k)}" width="{w}" customWidth="1"/>'
                for k, w in sorted(sh.col_widths.items(), key=lambda kv: col_index(kv[0]))) + "</cols>"
        af = f'<autoFilter ref="{sh.autofilter}"/>' if sh.autofilter else ""
        mg = ""
        if sh.merged:
            mg = f'<mergeCells count="{len(sh.merged)}">' + "".join(
                f'<mergeCell ref="{m}"/>' for m in sh.merged) + "</mergeCells>"
        sheet_xml.append(
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{NS["m"]}" xmlns:r="{NS["r"]}"><dimension ref="{dim}"/>'
            f'<sheetViews><sheetView workbookViewId="0"/></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
            f'{cols}<sheetData>{"".join(rows_xml)}</sheetData>{af}{mg}</worksheet>')

    hid_attr = ' state="hidden"'
    wb_sheets = "".join(
        f'<sheet name="{escape(sh.name, {chr(34): "&quot;"})}" sheetId="{i}"'
        f'{hid_attr if sh.hidden else ""} r:id="rId{i}"/>'
        for i, sh in enumerate(sheets, start=1))
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{NS["m"]}" xmlns:r="{NS["r"]}">'
                '<bookViews><workbookView/></bookViews>'
                f'<sheets>{wb_sheets}</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
    n = len(sheets)
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               f'<Relationships xmlns="{NS["pr"]}">'
               + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                         for i in range(1, n + 1))
               + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
               + f'<Relationship Id="rId{n + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
               '</Relationships>')
    sst_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               f'<sst xmlns="{NS["m"]}" count="{len(sst)}" uniqueCount="{len(sst)}">'
               + "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in sst) + "</sst>")
    ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
              + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                        for i in range(1, n + 1))
              + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
              '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
              '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{NS["pr"]}"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')

    fixed = (1980, 1, 1, 0, 0, 0)  # deterministic zip timestamps
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: str) -> None:
            zi = zipfile.ZipInfo(name, fixed)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data.encode("utf-8"))
        put("[Content_Types].xml", ctypes)
        put("_rels/.rels", rels)
        put("xl/workbook.xml", workbook)
        put("xl/_rels/workbook.xml.rels", wb_rels)
        put("xl/styles.xml", styles.xml())
        put("xl/sharedStrings.xml", sst_xml)
        for i, sx in enumerate(sheet_xml, start=1):
            put(f"xl/worksheets/sheet{i}.xml", sx)
    return path


# ---------------------------------------------------------------- reader

@dataclass
class Cell:
    value: Any                 # str | float | int | bool | None ; numbers as float unless integral
    type: str                  # n, s, b, str, inlineStr, e, d
    fmt: str = "General"
    formula: str | None = None
    bold: bool = False

    @property
    def is_date(self) -> bool:
        return self.type == "n" and is_date_format(self.fmt) and isinstance(self.value, (int, float))

    def as_datetime(self) -> _dt.datetime | None:
        if self.type == "d" and isinstance(self.value, str):
            return _dt.datetime.fromisoformat(self.value)
        return from_serial(self.value) if self.is_date else None


@dataclass
class SheetData:
    name: str
    state: str = "visible"
    cells: dict[tuple[int, int], Cell] = field(default_factory=dict)
    hidden_rows: set[int] = field(default_factory=set)
    merged: list[str] = field(default_factory=list)

    def cell(self, ref: str) -> Cell | None:
        return self.cells.get(ref_to_rc(ref))

    def value(self, ref: str) -> Any:
        c = self.cell(ref)
        return None if c is None else c.value

    @property
    def max_row(self) -> int:
        return max((r for r, _ in self.cells), default=0)

    @property
    def max_col(self) -> int:
        return max((c for _, c in self.cells), default=0)

    def rows(self, values_only: bool = True) -> list[list[Any]]:
        out = []
        for r in range(1, self.max_row + 1):
            row = []
            for c in range(1, self.max_col + 1):
                cell = self.cells.get((r, c))
                row.append(cell if not values_only else (None if cell is None else cell.value))
            out.append(row)
        return out


@dataclass
class Workbook:
    sheets: dict[str, SheetData]
    order: list[str]

    def __getitem__(self, name: str) -> SheetData:
        return self.sheets[name]

    @property
    def first(self) -> SheetData:
        return self.sheets[self.order[0]]


def _num(s: str) -> float | int:
    f = float(s)
    return int(f) if f.is_integer() and abs(f) < 2**53 and "e" not in s.lower() and "." not in s else f


def read_xlsx(path: str | Path) -> Workbook:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())

        def xml(name: str) -> ET.Element:
            return ET.fromstring(z.read(name))

        wb = xml("xl/workbook.xml")
        rels = {}
        relname = "xl/_rels/workbook.xml.rels"
        if relname in names:
            for rel in xml(relname):
                tgt = rel.get("Target", "")
                tgt = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
                rels[rel.get("Id")] = re.sub(r"[^/]+/\.\./", "", tgt)

        sst: list[str] = []
        sst_name = next((n for n in names if n.lower() == "xl/sharedstrings.xml"), None)
        if sst_name:
            for si in xml(sst_name).findall(f"{_M}si"):
                sst.append("".join(t.text or "" for t in si.iter(f"{_M}t")
                                   if not _inside_rph(si, t)))

        fmts = dict(BUILTIN_FMT)
        xf_fmt: list[str] = []
        xf_bold: list[bool] = []
        if "xl/styles.xml" in names:
            st = xml("xl/styles.xml")
            nf = st.find(f"{_M}numFmts")
            if nf is not None:
                for e in nf:
                    fmts[int(e.get("numFmtId"))] = e.get("formatCode", "General")
            fonts = st.find(f"{_M}fonts")
            bold_fonts = []
            if fonts is not None:
                for fnt in fonts:
                    b = fnt.find(f"{_M}b")
                    bold_fonts.append(b is not None and b.get("val", "1") not in ("0", "false"))
            cx = st.find(f"{_M}cellXfs")
            if cx is not None:
                for xf in cx:
                    xf_fmt.append(fmts.get(int(xf.get("numFmtId", "0")), "General"))
                    fid = int(xf.get("fontId", "0"))
                    xf_bold.append(bold_fonts[fid] if fid < len(bold_fonts) else False)

        sheets: dict[str, SheetData] = {}
        order: list[str] = []
        for s in wb.find(f"{_M}sheets"):
            name = s.get("name")
            rid = s.get(f"{_R}id")
            target = rels.get(rid, "")
            sd = SheetData(name=name, state=s.get("state", "visible"))
            if target in names:
                root = xml(target)
                for row in root.iter(f"{_M}row"):
                    if row.get("hidden") in ("1", "true"):
                        sd.hidden_rows.add(int(row.get("r")))
                    for c in row.findall(f"{_M}c"):
                        r, col = ref_to_rc(c.get("r"))
                        t = c.get("t", "n")
                        sidx = int(c.get("s", "0"))
                        fmt = xf_fmt[sidx] if sidx < len(xf_fmt) else "General"
                        bold = xf_bold[sidx] if sidx < len(xf_bold) else False
                        fe = c.find(f"{_M}f")
                        formula = (fe.text or "") if fe is not None else None
                        ve = c.find(f"{_M}v")
                        raw = ve.text if ve is not None else None
                        if t == "s":
                            val = sst[int(raw)] if raw is not None else None
                        elif t == "inlineStr":
                            ise = c.find(f"{_M}is")
                            val = "".join(x.text or "" for x in ise.iter(f"{_M}t")) if ise is not None else ""
                        elif t == "b":
                            val = None if raw is None else raw in ("1", "true")
                        elif t in ("str", "e", "d"):
                            val = raw
                        else:
                            val = None if raw in (None, "") else _num(raw)
                        if val is None and formula is None and t != "inlineStr":
                            continue
                        sd.cells[(r, col)] = Cell(val, t, fmt, formula, bold)
                mc = root.find(f"{_M}mergeCells")
                if mc is not None:
                    sd.merged = [m.get("ref") for m in mc]
            sheets[name] = sd
            order.append(name)
    return Workbook(sheets, order)


def _inside_rph(si: ET.Element, t: ET.Element) -> bool:
    """Ignore phonetic runs (<rPh>) when joining shared-string text."""
    for rph in si.findall(f"{_M}rPh"):
        if t in list(rph.iter(f"{_M}t")):
            return True
    return False
