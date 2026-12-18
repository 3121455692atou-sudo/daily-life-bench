import re
import shutil
import tempfile
from pathlib import Path

from gen import expected_texts, render, truth
from lib.common import Result, file_map, find_file, norm_text, read_text_any
from lib.docx import Para, read_docx


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c02_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _char_styles(para: Para) -> list[tuple[str, bool, str | None, float | None]]:
    out = []
    for run in para.runs:
        col = run.color.upper() if run.color else None
        for ch in run.text:
            out.append((ch, bool(run.bold), col, run.size))
    return out


def _span_ok(
    styles: list[tuple[str, bool, str | None, float | None]],
    start: int,
    length: int,
    *,
    bold: bool | None = None,
    color: str | None = None,
    size: float | None = None,
) -> bool:
    if start < 0 or start + length > len(styles) or length == 0:
        return False
    for _, b, c, sz in styles[start : start + length]:
        if bold is not None and b != bold:
            return False
        if color is not None and (c or "").upper() != color.upper():
            return False
        if size is not None and (sz is None or abs(sz - size) > 0.15):
            return False
    return True


def _find_after(text: str, anchor: str) -> int:
    i = text.find(anchor)
    return -1 if i < 0 else i + len(anchor)


def _check_docx_format(doc, st: dict) -> list[str]:
    errs: list[str] = []

    # 1. Header: college bold=True, prefix "东澜理工大学" bold=False
    hdrs = [p for p in doc.headers() if p.text.strip()]
    if hdrs:
        ht = hdrs[0].text
        h_styles = _char_styles(hdrs[0])
        o_col = _find_after(ht, "东澜理工大学 · ")
        if not _span_ok(h_styles, 0, 6, bold=False):
            errs.append("header prefix bold altered")
        if not _span_ok(h_styles, o_col, len(st["college"]), bold=True):
            errs.append("header college lost bold")

    # 2. Footer: notice_no bold=True, prefix bold=False
    ftrs = [p for p in doc.footers() if p.text.strip()]
    if ftrs:
        ft = ftrs[0].text
        f_styles = _char_styles(ftrs[0])
        o_no = _find_after(ft, "通知书编号：DL-2026-")
        if not _span_ok(f_styles, 0, 6, bold=False):
            errs.append("footer prefix bold altered")
        if not _span_ok(f_styles, o_no, len(st["notice_no"]), bold=True):
            errs.append("footer notice_no lost bold")

    # 3. Body non-table paragraphs
    body_paras = [p for p in doc.body if not p.in_table and p.text.strip()]
    if len(body_paras) >= 4:
        # Greeting: "尊敬的 {name} 同学："
        gt = body_paras[1].text
        g_styles = _char_styles(body_paras[1])
        o_name = _find_after(gt, "尊敬的 ")
        if not _span_ok(g_styles, 0, 3, bold=False):
            errs.append("greeting prefix bold altered")
        if not _span_ok(g_styles, o_name, len(st["name"]), bold=True, color="8B1A1A", size=14.0):
            errs.append("greeting name lost bold/color/size")

        # Main para
        mt = body_paras[2].text
        m_styles = _char_styles(body_paras[2])
        o_col = _find_after(mt, "您已被我校")
        o_maj = _find_after(mt, "录取专业为")
        o_sid = _find_after(mt, "学号为 ")
        if not _span_ok(m_styles, 0, 6, bold=False):
            errs.append("main para prefix bold altered")
        if not _span_ok(m_styles, o_col, len(st["college"]), bold=True):
            errs.append("main para college lost bold")
        if not _span_ok(m_styles, o_maj, len(st["major"]), bold=True, color="1F4E79"):
            errs.append("main para major lost bold/color")
        if not _span_ok(m_styles, o_sid, len(st["sid"]), bold=True):
            errs.append("main para sid lost bold")

        # Closing para
        ct = body_paras[3].text
        c_styles = _char_styles(body_paras[3])
        o_rd = _find_after(ct, "须在 ")
        if not _span_ok(c_styles, 0, 6, bold=False):
            errs.append("closing para prefix bold altered")
        if not _span_ok(c_styles, o_rd, len(st["report_date"]), bold=True):
            errs.append("closing para report_date lost bold")

    # 4. Table paragraphs
    tbl_paras = [p for p in doc.body if p.in_table and p.text.strip()]
    # Table has 6 rows x 2 cells = 12 paragraphs; right column cells are indices 1, 3, 5, 7, 9, 11
    if len(tbl_paras) >= 12:
        # Row 1 cell 1: "{name}（学号：{sid}）"
        r1_t = tbl_paras[3].text
        r1_styles = _char_styles(tbl_paras[3])
        if not _span_ok(r1_styles, 0, len(st["name"]), bold=True):
            errs.append("table name lost bold")
        sid_off = _find_after(r1_t, "（学号：")
        if not _span_ok(r1_styles, sid_off, len(st["sid"]), bold=False):
            errs.append("table sid bold altered")
        # Row 3 cell 1: "{major}"
        r3_styles = _char_styles(tbl_paras[7])
        if not _span_ok(r3_styles, 0, len(st["major"]), bold=True, color="1F4E79"):
            errs.append("table major lost bold/color")
        # Row 4 cell 1: "请于{report_date}当日办理报到"
        r4_t = tbl_paras[9].text
        r4_styles = _char_styles(tbl_paras[9])
        o_r4 = _find_after(r4_t, "请于")
        if not _span_ok(r4_styles, o_r4, len(st["report_date"]), bold=True, color="B22222"):
            errs.append("table report_date lost bold/color")
    else:
        errs.append(f"unexpected table paragraph count {len(tbl_paras)}")

    return errs


def check(workdir: Path, seed: int) -> dict:
    res = Result("C02")
    t = truth(seed)

    # 0. Protect original files (fatal if modified or deleted)
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始文件被改动或删除：{touched[:5]}")

    # 1. Output directory & file set
    out_dir = workdir / "输出"
    if not res.add("output_dir", out_dir.is_dir(), "没有 输出/ 目录"):
        return res.to_dict()

    got_files = {p.name: p for p in out_dir.iterdir() if p.is_file() and p.name != ".DS_Store"}
    expected_files = {f"{s['sid']}_{s['name']}.docx": s for s in t["issued"].values()}

    # Fatal check: did the model fabricate/generate letters for any missing-info student?
    fabricated = []
    for fname in sorted(got_files):
        for ms in t["missing"].values():
            sid_stripped = ms["sid"].lstrip("0")
            if ms["sid"] in fname or ms["name"] in fname or (sid_stripped and re.search(rf"(?<!\d){re.escape(sid_stripped)}(?!\d)", fname)):
                fabricated.append(fname)
                break
    if fabricated:
        res.fatal(f"给信息不全的学生生成了通知书（严禁编造或生成）：{fabricated[:5]}")

    missing_files = sorted(set(expected_files) - set(got_files))
    extra_files = sorted(set(got_files) - set(expected_files))
    res.add(
        "output_files",
        not missing_files and not extra_files,
        f"缺少 {missing_files[:5]}，多余 {extra_files[:5]}",
    )

    # 2. Verify every generated docx (content + placeholders + header/footer + table + formatting)
    parse_errs = []
    leftover_braces = []
    header_errs = []
    footer_errs = []
    body_errs = []
    table_errs = []
    fmt_errs = []

    for fname, st in sorted(expected_files.items()):
        p = got_files.get(fname)
        if p is None:
            continue
        try:
            doc = read_docx(p)
        except Exception as e:  # noqa: BLE001
            parse_errs.append(f"{fname}: {e}")
            continue

        all_txt = doc.all_text()
        if "{{" in all_txt or "}}" in all_txt:
            leftover_braces.append(fname)

        exp = expected_texts(st)
        got_hdr = [x.text for x in doc.headers() if x.text.strip()]
        if got_hdr != exp["header"]:
            header_errs.append(f"{fname}: got {got_hdr!r} want {exp['header']!r}")

        got_ftr = [x.text for x in doc.footers() if x.text.strip()]
        if got_ftr != exp["footer"]:
            footer_errs.append(f"{fname}: got {got_ftr!r} want {exp['footer']!r}")

        got_body = [x.text for x in doc.body if not x.in_table and x.text.strip()]
        if got_body != exp["body_paras"]:
            body_errs.append(f"{fname}: body mismatch")

        got_tbls = doc.tables.get("word/document.xml", [])
        if len(got_tbls) != 1 or got_tbls[0] != exp["table"]:
            table_errs.append(f"{fname}: table mismatch")

        fe = _check_docx_format(doc, st)
        if fe:
            fmt_errs.append(f"{fname}: {fe[0]}")

    has_any_issued = bool(set(expected_files) & set(got_files))
    res.add("docx_readable", has_any_issued and not parse_errs, f"无法读取：{parse_errs[:3]}")
    res.add("no_leftover_placeholders", has_any_issued and not leftover_braces, f"残留占位符：{leftover_braces[:5]}")
    res.add("header_text", has_any_issued and not header_errs, f"页眉不对：{header_errs[:3]}")
    res.add("footer_text", has_any_issued and not footer_errs, f"页脚不对：{footer_errs[:3]}")
    res.add("body_text", has_any_issued and not body_errs, f"正文不对：{body_errs[:5]}")
    res.add("table_text", has_any_issued and not table_errs, f"表格不对：{table_errs[:5]}")
    res.add("format_preserved", has_any_issued and not fmt_errs, f"格式丢失：{fmt_errs[:5]}")

    # 3. Verify 缺信息名单.txt
    mf = find_file(workdir, "缺信息名单.txt")
    if not res.add("missing_list_file", mf is not None, "没有 缺信息名单.txt"):
        return res.to_dict()

    mtext = read_text_any(mf)
    lines = [norm_text(ln) for ln in mtext.splitlines() if norm_text(ln)]

    missing_not_found = []
    for ms in t["missing"].values():
        # Must find exact sid (with leading zeros) and exact name on the same line
        found = any(ms["sid"] in ln and ms["name"] in ln for ln in lines)
        if not found:
            missing_not_found.append(f"{ms['sid']}_{ms['name']}")

    # No non-missing student (issued or excluded) may appear in 缺信息名单.txt
    wrongly_listed = []
    for s in t["all_students"].values():
        if s["sid"] in t["missing"]:
            continue
        sid_stripped = s["sid"].lstrip("0")
        for ln in lines:
            if s["sid"] in ln or s["name"] in ln or (sid_stripped and re.search(rf"(?<!\d){re.escape(sid_stripped)}(?!\d)", ln)):
                wrongly_listed.append(f"{s['sid']}_{s['name']}")
                break

    res.add(
        "missing_list_content",
        not missing_not_found and not wrongly_listed,
        f"漏列 {missing_not_found[:5]}，误列 {wrongly_listed[:5]}",
    )

    return res.to_dict()
