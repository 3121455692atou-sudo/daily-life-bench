"""Minimal .docx writer and reader (standard library only).

Writer: paragraphs made of runs (bold / italic / size / East-Asian font / color /
underline), alignment, tables, page breaks, a header and a footer. Runs are
written exactly as given, so a placeholder can be split across runs on purpose
(as Word does after editing).

Reader: paragraphs with run formatting for document, headers, footers, and tables
(cell text), from files written by Word / LibreOffice / python-docx / this writer.
"""
from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = "{%s}" % W
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# ---------------------------------------------------------------- writer

@dataclass
class R:
    text: str
    bold: bool = False
    italic: bool = False
    size: float | None = None        # points
    font: str | None = None          # applied to ascii, hAnsi and eastAsia
    color: str | None = None         # "FF0000"
    underline: bool = False


@dataclass
class P:
    runs: list[R | str] = field(default_factory=list)
    align: str | None = None         # left / center / right / both
    style: str | None = None         # e.g. "Heading1" (must exist in styles; we ship Heading1/Heading2)


@dataclass
class T:
    rows: list[list[P | str | list[P]]] = field(default_factory=list)


class PageBreak:
    pass


def _run_xml(r: R | str) -> str:
    if isinstance(r, str):
        r = R(r)
    props = []
    if r.font:
        f = escape(r.font, {'"': "&quot;"})
        props.append(f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}"/>')
    if r.bold:
        props.append("<w:b/><w:bCs/>")
    if r.italic:
        props.append("<w:i/>")
    if r.color:
        props.append(f'<w:color w:val="{r.color}"/>')
    if r.size:
        hs = int(round(r.size * 2))
        props.append(f'<w:sz w:val="{hs}"/><w:szCs w:val="{hs}"/>')
    if r.underline:
        props.append('<w:u w:val="single"/>')
    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    parts = r.text.split("\n")
    body = '<w:br/>'.join(f'<w:t xml:space="preserve">{escape(x)}</w:t>' for x in parts)
    return f"<w:r>{rpr}{body}</w:r>"


def _p_xml(p: P | str) -> str:
    if isinstance(p, str):
        p = P([R(p)])
    ppr = []
    if p.style:
        ppr.append(f'<w:pStyle w:val="{p.style}"/>')
    if p.align:
        ppr.append(f'<w:jc w:val="{p.align}"/>')
    pp = f"<w:pPr>{''.join(ppr)}</w:pPr>" if ppr else ""
    return f"<w:p>{pp}{''.join(_run_xml(r) for r in p.runs)}</w:p>"


def _block_xml(b) -> str:
    if isinstance(b, PageBreak):
        return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
    if isinstance(b, T):
        ncols = max((len(r) for r in b.rows), default=1)
        grid = "".join('<w:gridCol w:w="2000"/>' for _ in range(ncols))
        rows = []
        for row in b.rows:
            cells = []
            for cell in row:
                paras = cell if isinstance(cell, list) else [cell]
                cells.append('<w:tc><w:tcPr><w:tcW w:w="2000" w:type="dxa"/></w:tcPr>'
                             + "".join(_p_xml(x) for x in paras) + "</w:tc>")
            rows.append(f"<w:tr>{''.join(cells)}</w:tr>")
        return ('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
                '<w:tblBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/>'
                '<w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/>'
                '<w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/></w:tblBorders>'
                f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(rows)}</w:tbl>')
    return _p_xml(b)


_STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}">'
           '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" '
           'w:eastAsia="宋体"/><w:sz w:val="24"/></w:rPr></w:rPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
           '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
           '<w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
           '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
           '<w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
           '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style>'
           '</w:styles>')


def write_docx(path: str | Path, body: list, header: list | None = None, footer: list | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sect_refs = ""
    rels = [f'<Relationship Id="rId1" Type="{RNS}/styles" Target="styles.xml"/>']
    overrides = []
    parts: dict[str, str] = {}
    if header:
        rels.append(f'<Relationship Id="rId2" Type="{RNS}/header" Target="header1.xml"/>')
        sect_refs += '<w:headerReference w:type="default" r:id="rId2"/>'
        parts["word/header1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                     f'<w:hdr xmlns:w="{W}" xmlns:r="{RNS}">' + "".join(_block_xml(b) for b in header) + "</w:hdr>")
        overrides.append('<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>')
    if footer:
        rels.append(f'<Relationship Id="rId3" Type="{RNS}/footer" Target="footer1.xml"/>')
        sect_refs += '<w:footerReference w:type="default" r:id="rId3"/>'
        parts["word/footer1.xml"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                     f'<w:ftr xmlns:w="{W}" xmlns:r="{RNS}">' + "".join(_block_xml(b) for b in footer) + "</w:ftr>")
        overrides.append('<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>')
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:document xmlns:w="{W}" xmlns:r="{RNS}"><w:body>'
           + "".join(_block_xml(b) for b in body)
           + f'<w:sectPr>{sect_refs}<w:pgSz w:w="11906" w:h="16838"/>'
             '<w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:header="851" w:footer="992" w:gutter="0"/>'
             '</w:sectPr></w:body></w:document>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
              '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
              + "".join(overrides) + "</Types>")
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 f'<Relationship Id="rId1" Type="{RNS}/officeDocument" Target="word/document.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(rels) + "</Relationships>")
    fixed = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: str) -> None:
            zi = zipfile.ZipInfo(name, fixed)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data.encode("utf-8"))
        put("[Content_Types].xml", ctypes)
        put("_rels/.rels", root_rels)
        put("word/document.xml", doc)
        put("word/_rels/document.xml.rels", doc_rels)
        put("word/styles.xml", _STYLES)
        for k, v in parts.items():
            put(k, v)
    return path


# ---------------------------------------------------------------- reader

@dataclass
class RunInfo:
    text: str
    bold: bool = False
    italic: bool = False
    size: float | None = None
    font: str | None = None
    color: str | None = None
    underline: bool = False


@dataclass
class Para:
    runs: list[RunInfo]
    style: str | None = None
    align: str | None = None
    in_table: bool = False

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass
class DocxData:
    parts: dict[str, list[Para]]                 # part name -> paragraphs in order (incl. table paragraphs)
    tables: dict[str, list[list[list[str]]]]     # part name -> tables -> rows -> cell texts

    @property
    def body(self) -> list[Para]:
        return self.parts.get("word/document.xml", [])

    def headers(self) -> list[Para]:
        return [p for k, v in sorted(self.parts.items()) if "/header" in k for p in v]

    def footers(self) -> list[Para]:
        return [p for k, v in sorted(self.parts.items()) if "/footer" in k for p in v]

    def all_text(self) -> str:
        return "\n".join(p.text for k in sorted(self.parts) for p in self.parts[k])


def _on(el: ET.Element | None) -> bool:
    return el is not None and el.get(f"{_W}val", "true") not in ("0", "false", "none")


def _read_run(r: ET.Element) -> RunInfo:
    text = []
    for ch in r:
        tag = ch.tag
        if tag == f"{_W}t":
            text.append(ch.text or "")
        elif tag == f"{_W}tab":
            text.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            if ch.get(f"{_W}type") != "page":
                text.append("\n")
    rpr = r.find(f"{_W}rPr")
    info = RunInfo("".join(text))
    if rpr is not None:
        info.bold = _on(rpr.find(f"{_W}b"))
        info.italic = _on(rpr.find(f"{_W}i"))
        sz = rpr.find(f"{_W}sz")
        if sz is not None and sz.get(f"{_W}val"):
            info.size = int(sz.get(f"{_W}val")) / 2
        rf = rpr.find(f"{_W}rFonts")
        if rf is not None:
            info.font = rf.get(f"{_W}eastAsia") or rf.get(f"{_W}ascii") or rf.get(f"{_W}hAnsi")
        col = rpr.find(f"{_W}color")
        if col is not None:
            info.color = col.get(f"{_W}val")
        info.underline = _on(rpr.find(f"{_W}u"))
    return info


def _read_para(p: ET.Element, in_table: bool) -> Para:
    runs = []
    for el in p.iter():
        if el.tag == f"{_W}r":
            runs.append(_read_run(el))
    ppr = p.find(f"{_W}pPr")
    style = align = None
    if ppr is not None:
        ps = ppr.find(f"{_W}pStyle")
        style = ps.get(f"{_W}val") if ps is not None else None
        jc = ppr.find(f"{_W}jc")
        align = jc.get(f"{_W}val") if jc is not None else None
    return Para(runs, style, align, in_table)


def _walk(el: ET.Element, paras: list[Para], tables: list, in_table: bool = False) -> None:
    for ch in el:
        if ch.tag == f"{_W}p":
            paras.append(_read_para(ch, in_table))
        elif ch.tag == f"{_W}tbl":
            tbl = []
            for tr in ch.findall(f"{_W}tr"):
                row = []
                for tc in tr.findall(f"{_W}tc"):
                    cell_paras: list[Para] = []
                    _walk(tc, cell_paras, tables, True)
                    paras.extend(cell_paras)
                    row.append("\n".join(p.text for p in cell_paras))
                tbl.append(row)
            tables.append(tbl)
        elif ch.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}body", f"{_W}customXml", f"{_W}smartTag"):
            _walk(ch, paras, tables, in_table)


def read_docx(path: str | Path) -> DocxData:
    parts: dict[str, list[Para]] = {}
    tables: dict[str, list] = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name == "word/document.xml" or (name.startswith("word/header") or name.startswith("word/footer")) and name.endswith(".xml"):
                root = ET.fromstring(z.read(name))
                paras: list[Para] = []
                tbls: list = []
                start = root.find(f"{_W}body") if name == "word/document.xml" else root
                if start is not None:
                    _walk(start, paras, tbls)
                parts[name] = paras
                tables[name] = tbls
    return DocxData(parts, tables)
