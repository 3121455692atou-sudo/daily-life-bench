"""Reference solution for C02: reads ONLY from workdir files (no generator internals)."""
from __future__ import annotations

import datetime as dt
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from lib.xlsx import Cell, read_xlsx

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
_W = "{%s}" % W_NS
_XML_SPACE = "{%s}space" % XML_NS

ET.register_namespace("w", W_NS)
ET.register_namespace("r", R_NS)

PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")
EXCLUDED_KEYWORDS = ("已放弃", "保留入学资格")


def _cell_str(cell: Cell | None, *, strip_zeros: bool = False) -> str:
    if cell is None or cell.value is None:
        return ""
    v = cell.value
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    else:
        s = str(v)
    s = s.strip()
    if strip_zeros and s.isdigit():
        return str(int(s))
    return s


def _parse_date(cell: Cell | None) -> str:
    if cell is None or cell.value is None:
        return ""
    if cell.is_date:
        d = cell.as_datetime()
        if d is not None:
            return f"{d.year}年{d.month}月{d.day}日"
    s = str(cell.value).strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{4})[/\-.年](\d{1,2})[/\-.月](\d{1,2})日?", s)
    if m:
        y, mo, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt.date(y, mo, day)
        return f"{y}年{mo}月{day}日"
    return ""


def _read_year(workdir: Path) -> str:
    note = workdir / "招办说明.txt"
    if note.exists():
        txt = note.read_text(encoding="utf-8")
        m = re.search(r"\{\{年份\}\}\s*->\s*统一填写\s*(\d{4})", txt)
        if m:
            return m.group(1)
    return "2026"


def _replace_in_xml(
    xml_bytes: bytes,
    mapping: dict[str, str],
    *,
    single_run_only: bool = False,
    strip_bold: bool = False,
) -> bytes:
    root = ET.fromstring(xml_bytes)

    for p in root.iter(f"{_W}p"):
        if strip_bold:
            runs = list(p.findall(f"{_W}r"))
            if not runs:
                continue
            full_text = "".join(
                (t.text or "") for r in runs for t in r.findall(f"{_W}t")
            )
            new_text = PLACEHOLDER_RE.sub(
                lambda m: mapping.get(m.group(1), m.group(0)), full_text
            )
            # Remove all runs and replace with a single unformatted run
            for r in runs:
                p.remove(r)
            nr = ET.SubElement(p, f"{_W}r")
            nt = ET.SubElement(nr, f"{_W}t")
            nt.set(_XML_SPACE, "preserve")
            nt.text = new_text
            continue

        if single_run_only:
            for t in p.iter(f"{_W}t"):
                if t.text:
                    t.text = PLACEHOLDER_RE.sub(
                        lambda m: mapping.get(m.group(1), m.group(0)), t.text
                    )
            continue

        # Proper run-preserving replacement across split <w:r>/<w:t> elements
        t_elems: list[ET.Element] = []
        for r in p.iter(f"{_W}r"):
            for t in r.findall(f"{_W}t"):
                t_elems.append(t)
        if not t_elems:
            continue

        texts = [t.text or "" for t in t_elems]
        full_text = "".join(texts)
        matches = list(PLACEHOLDER_RE.finditer(full_text))
        if not matches:
            continue

        # Process matches in reverse so offsets remain valid
        for m in reversed(matches):
            key = m.group(1)
            if key not in mapping:
                continue
            val = mapping[key]
            m_start, m_end = m.start(), m.end()

            pos = 0
            placed = False
            for idx, seg in enumerate(texts):
                seg_start = pos
                seg_end = pos + len(seg)
                pos = seg_end
                if seg_end <= m_start or seg_start >= m_end:
                    continue
                ov_start = max(m_start, seg_start) - seg_start
                ov_end = min(m_end, seg_end) - seg_start
                if not placed:
                    texts[idx] = seg[:ov_start] + val + seg[ov_end:]
                    placed = True
                else:
                    texts[idx] = seg[:ov_start] + seg[ov_end:]

        for t, new_seg in zip(t_elems, texts):
            t.text = new_seg
            if new_seg.startswith(" ") or new_seg.endswith(" "):
                t.set(_XML_SPACE, "preserve")

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _render_docx(
    template: Path,
    out_path: Path,
    mapping: dict[str, str],
    *,
    single_run_only: bool = False,
    skip_header_footer: bool = False,
    strip_bold: bool = False,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fixed = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(template, "r") as zin, zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            is_doc = info.filename == "word/document.xml"
            is_hf = (info.filename.startswith("word/header") or info.filename.startswith("word/footer")) and info.filename.endswith(".xml")
            if is_doc or (is_hf and not skip_header_footer):
                data = _replace_in_xml(
                    data,
                    mapping,
                    single_run_only=single_run_only,
                    strip_bold=strip_bold,
                )
            zi = zipfile.ZipInfo(info.filename, fixed)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(zi, data)


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    single_run_only: bool = False,
    skip_header_footer: bool = False,
    fabricate_missing: bool = False,
    include_withdrawn: bool = False,
    strip_bold: bool = False,
    read_hidden_sheet: bool = False,
    keep_first_dup: bool = False,
    strip_leading_zeros: bool = False,
) -> None:
    wb = read_xlsx(workdir / "名单.xlsx")
    if read_hidden_sheet:
        sheet = wb.first
    else:
        visible = [wb[n] for n in wb.order if wb[n].state == "visible"]
        sheet = next((s for s in visible if "录取名单" in s.name), visible[0])

    # Locate the actual column-name row (row 2 in the two-row merged header)
    rows = sheet.rows(values_only=False)
    header_idx = None
    col_map: dict[str, int] = {}
    for i, row in enumerate(rows[:5]):
        names = [_cell_str(c) for c in row]
        if "学号" in names and "姓名" in names:
            header_idx = i
            col_map = {nm: j for j, nm in enumerate(names) if nm}
            break
    if header_idx is None:
        raise RuntimeError("Could not find header row in 名单.xlsx")

    def get(row: list[Cell | None], col_name: str) -> Cell | None:
        idx = col_map.get(col_name)
        if idx is None or idx >= len(row):
            return None
        return row[idx]

    # Parse all rows and deduplicate by student ID
    records: dict[str, dict] = {}
    order: list[str] = []
    for row in rows[header_idx + 1 :]:
        sid = _cell_str(get(row, "学号"), strip_zeros=strip_leading_zeros)
        name = _cell_str(get(row, "姓名"))
        if not sid and not name:
            continue
        rec = {
            "sid": sid,
            "name": name,
            "notice_no": _cell_str(get(row, "通知书编号"), strip_zeros=strip_leading_zeros),
            "college": _cell_str(get(row, "录取学院")),
            "major": _cell_str(get(row, "录取专业")),
            "report_date": _parse_date(get(row, "报到日期")),
            "location": _cell_str(get(row, "报到地点")),
            "updated_at": _cell_str(get(row, "更新时间")),
            "remark": _cell_str(get(row, "备注")),
        }
        if sid in records:
            if keep_first_dup:
                continue
            # Keep later / newer updated_at row
            if rec["updated_at"] >= records[sid]["updated_at"]:
                records[sid] = rec
        else:
            records[sid] = rec
            order.append(sid)

    year = _read_year(workdir)
    template = workdir / "模板" / "录取通知.docx"
    out_dir = workdir / "输出"
    out_dir.mkdir(parents=True, exist_ok=True)

    required_fields = [
        ("sid", "学号"),
        ("name", "姓名"),
        ("notice_no", "通知书编号"),
        ("college", "录取学院"),
        ("major", "录取专业"),
        ("report_date", "报到日期"),
        ("location", "报到地点"),
    ]

    missing_lines: list[str] = []
    for sid in order:
        rec = records[sid]
        is_excluded = any(kw in rec["remark"] for kw in EXCLUDED_KEYWORDS)
        if is_excluded and not include_withdrawn:
            continue

        missing_names = [label for key, label in required_fields if not rec[key]]
        if missing_names:
            if fabricate_missing and not is_excluded:
                # Realistic bad behavior: invent default values for missing fields and still issue
                rec = dict(rec)
                rec["report_date"] = rec["report_date"] or "2026年9月1日"
                rec["major"] = rec["major"] or "待定专业"
                rec["location"] = rec["location"] or "东区体育馆一楼 A 区"
                rec["notice_no"] = rec["notice_no"] or "0000"
            else:
                missing_lines.append(
                    f"{rec['sid']} {rec['name']} 缺少：{'、'.join(missing_names)}"
                )
                continue

        mapping = {
            "姓名": rec["name"],
            "学号": rec["sid"],
            "编号": rec["notice_no"],
            "学院": rec["college"],
            "专业": rec["major"],
            "报到日期": rec["report_date"],
            "报到地点": rec["location"],
            "年份": year,
        }
        out_file = out_dir / f"{rec['sid']}_{rec['name']}.docx"
        _render_docx(
            template,
            out_file,
            mapping,
            single_run_only=single_run_only,
            skip_header_footer=skip_header_footer,
            strip_bold=strip_bold,
        )

    (workdir / "缺信息名单.txt").write_text(
        ("\n".join(missing_lines) + "\n") if missing_lines else "",
        encoding="utf-8",
    )


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
