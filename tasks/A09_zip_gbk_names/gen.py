"""Generator for A09: Windows-created ZIP with mixed GBK/GB18030/UTF-8 names,
nested ZIP, mixed text encodings (GB18030/GBK/UTF-8/UTF-16LE), valid binary
PNG/PDF files, Windows backslash path, and system junk.

Truth is constructed directly alongside the archive bytes.
"""
from __future__ import annotations

import hashlib
import io
import struct
import unicodedata
import zlib
from pathlib import Path

from lib.common import rng, write

FIXED_DT = (2026, 11, 20, 14, 30, 0)
RARE_GB18030 = ["䶮", "𠮷", "䲜", "㛃", "㶲", "𬌗"]  # Valid GB18030, NOT in GBK
SURNAMES = list("陶陆顾沈梁韩彭董肖袁潘谢苏卢程魏")
GIVEN = list("明远清雅志成晓晨嘉文思齐宇轩静怡")
DEPTS = ["华东交付组", "供应链核算组", "政企实施组", "华南售后组", "采购协同组"]
PROJECTS = ["星澜ERP升级", "青松仓储改造", "云帆结算二期", "远航物流对接", "锦程财务中台"]


def _assert_nfc_eq_nfd(s: str) -> None:
    assert unicodedata.normalize("NFC", s) == unicodedata.normalize("NFD", s), f"NFC!=NFD: {s!r}"


def _encode_gb18030_name(path_str: str, allow_backslash: bool = False) -> bytes:
    """Encode a ZIP path as GB18030, verifying no Chinese char leaks '/' or '\\'."""
    _assert_nfc_eq_nfd(path_str)
    sep = "\\" if allow_backslash and "\\" in path_str else "/"
    raw_parts: list[bytes] = []
    for part in path_str.split(sep):
        b = part.encode("gb18030")
        assert b"/" not in b and b"\\" not in b, f"Separator byte leaked in {part!r}: {b!r}"
        raw_parts.append(b)
    raw = sep.encode("ascii").join(raw_parts)
    if any(c > 127 for c in raw):
        try:
            raw.decode("utf-8")
            raise AssertionError(f"GB18030 name accidentally valid UTF-8: {path_str!r}")
        except UnicodeDecodeError:
            pass
    return raw


def _make_zip(entries: list[tuple[bytes, bytes, bool, bool]]) -> bytes:
    """Build a deterministic ZIP archive with exact raw filename bytes and UTF-8 flag bit.

    Each entry is (raw_name_bytes, file_data_bytes, utf8_flag, is_dir).
    """
    dosdate = ((FIXED_DT[0] - 1980) << 9) | (FIXED_DT[1] << 5) | FIXED_DT[2]
    dostime = (FIXED_DT[3] << 11) | (FIXED_DT[4] << 5) | (FIXED_DT[5] // 2)
    out = io.BytesIO()
    cd = io.BytesIO()
    for raw_name, data, utf8_flag, is_dir in entries:
        offset = out.tell()
        flags = 0x0800 if utf8_flag else 0x0000
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if is_dir or not data:
            method = 0
            comp = b""
        else:
            method = 8
            co = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-15)
            comp = co.compress(data) + co.flush()
        lh = struct.pack(
            "<4sHHHHHIIIHH",
            b"PK\x03\x04", 20, flags, method, dostime, dosdate,
            crc, len(comp), len(data), len(raw_name), 0,
        )
        out.write(lh + raw_name + comp)
        ext_attr = 0x10 if is_dir else 0x20
        ch = struct.pack(
            "<4sHHHHHHIIIHHHHHII",
            b"PK\x01\x02", 20, 20, flags, method, dostime, dosdate,
            crc, len(comp), len(data), len(raw_name), 0, 0, 0, 0, ext_attr, offset,
        )
        cd.write(ch + raw_name)
    cd_offset = out.tell()
    cd_bytes = cd.getvalue()
    out.write(cd_bytes)
    eocd = struct.pack(
        "<4sHHHHIIH",
        b"PK\x05\x06", 0, 0, len(entries), len(entries), len(cd_bytes), cd_offset, 0,
    )
    out.write(eocd)
    return out.getvalue()


def _make_png(w: int, h: int, base_rgb: tuple[int, int, int]) -> bytes:
    """Create a minimal valid deterministic RGB PNG image (stdlib only)."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = bytearray()
    r0, g0, b0 = base_rgb
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend(((r0 + x * 9 + y * 3) % 256, (g0 + y * 13) % 256, (b0 + x * 5 + y * 7) % 256))
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _make_pdf(code: str, amount_cent: int) -> bytes:
    """Create a minimal valid deterministic PDF 1.4 with binary header & FlateDecode stream."""
    stream_src = f"BT /F1 12 Tf 72 720 Td (Receipt {code} Amount {amount_cent / 100:.2f} CNY) Tj ET\n".encode("ascii")
    comp = zlib.compress(stream_src, level=6)
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (f"5 0 obj\n<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
         + comp + b"\nendstream\nendobj\n"),
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for o in objs:
        offsets.append(len(out))
        out.extend(o)
    xref = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def _assert_not_utf8(b: bytes, label: str) -> None:
    try:
        b.decode("utf-8")
        raise AssertionError(f"{label} unexpectedly valid UTF-8")
    except UnicodeDecodeError:
        pass


def _assert_not_gbk(b: bytes, label: str) -> None:
    try:
        b.decode("gbk")
        raise AssertionError(f"{label} unexpectedly valid GBK")
    except UnicodeDecodeError:
        pass


def _build_spec(seed: int) -> dict:
    r = rng(seed, "spec")
    rare1, rare2, rare3 = r.sample(RARE_GB18030, 3)
    staff_a = r.choice(SURNAMES) + rare1
    staff_b = r.choice(SURNAMES) + "".join(r.sample(GIVEN, 2))
    staff_c = r.choice(SURNAMES) + "".join(r.sample(GIVEN, 2))
    dept = r.choice(DEPTS)
    proj = r.choice(PROJECTS)
    quarter = r.choice(["2026Q3", "2026Q4"])
    code = f"PRJ-{r.randint(201, 989)}"
    ver = f"v{r.randint(2, 6)}.{r.randint(1, 9)}"
    amt1 = r.randint(1200, 9800) * 10 + 50
    amt2 = r.randint(300, 4500) * 10 + 80
    amt3 = r.randint(800, 7200) * 10

    # ---- Text contents (canonical UTF-8 str with \n) ----
    t_req = (
        f"项目名称：{proj}（编号 {code}）\n"
        f"负责部门：{dept}\n"
        f"接口人：{staff_a}、{staff_b}\n"
        f"说明：本文件含生僻字人名（{staff_a}），老系统以 GB18030 保存，严禁用纯 GBK 强转。\n"
        f"交付节点：{quarter} 月底前完成联调并归档。\n"
    )
    t_minutes = (
        f"# {proj} 周例会纪要\n"
        f"- 参会人员：{staff_b}、{staff_c}\n"
        f"- 结论1：数据库切换窗口定在周六凌晨两点，提前发停机通知。\n"
        f"- 结论2：本纪要本身已是 UTF-8 编码，切勿当成 GBK 二次转码。\n"
        f"- 预算复核：合计 {amt1 / 100:.2f} 元。\n"
    )
    t_clients_csv = (
        "编号,客户名称,联系人,区域,状态\n"
        f"C{r.randint(100, 499)},锦晖贸易有限公司,{staff_b},华东,已签约\n"
        f"C{r.randint(500, 899)},恒达机电厂,{staff_c},华南,对账中\n"
        f"C{r.randint(900, 999)},晨光物流中心,周明,西南,待回款\n"
    )
    t_confirm_utf8 = (
        f"【{quarter} 确认清单 ✅】\n"
        f"项目：{proj}（{code}）\n"
        f"1. 需求说明已评审通过。\n"
        f"2. 架构图与审批回执已核对无误。\n"
        f"3. 负责人签字：{staff_b}\n"
    )
    t_expense_csv = (
        "单号,事由,经办人,金额,备注\n"
        f"BX{r.randint(1001, 4999)},差旅住宿,{staff_b},{amt2 / 100:.2f},已附发票\n"
        f"BX{r.randint(5001, 8999)},测试机采购,{staff_c},{amt3 / 100:.2f},走项目预算\n"
    )
    t_reconcile_u16 = (
        f"财务对账备忘（{code}）\n"
        f"本月报销总额：{(amt2 + amt3) / 100:.2f} 元\n"
        f"核对人：{staff_c}\n"
        f"备注：由 Windows 记事本按 Unicode（UTF-16LE）保存。\n"
    )
    t_handover_u16 = (
        f"交接记录 - {staff_a}\n"
        f"所属部门：{dept}\n"
        f"交接事项：\n"
        f"1. 测试环境账号清单已移交 {staff_b}。\n"
        f"2. 历史单据扫描件见财务目录。\n"
    )
    t_design_gbk = (
        f"设计版本说明（{ver}）\n"
        f"关联项目：{proj}\n"
        f"修改点：调整首页导航栏间距，统一导出表格字体与颜色规范。\n"
        f"审定：{staff_c}\n"
    )

    # ---- Inner 附件.zip text contents ----
    t_inner_contract = (
        f"补充合同条款（{code}）\n"
        f"甲方代表：{staff_a}（含 GB18030 生僻字 {rare2} 核验项）\n"
        f"验收标准：所有接口响应时间不超过 500 毫秒，月度可用性不低于 99.9%。\n"
    )
    t_inner_contacts_csv = (
        "序号,姓名,岗位,备注\n"
        f"1,{staff_a},项目经理,主联系人\n"
        f"2,{staff_b},后端开发,值班人\n"
        f"3,{staff_c},财务复核,周一至周五\n"
    )
    t_inner_check_utf8 = (
        f"附件核对表 📌（{code}）\n"
        f"- 合同条款：已确认\n"
        f"- 联系人清单：已更新\n"
        f"- 示意图：原图勿压缩或改编码\n"
    )
    t_inner_changelog_u16 = (
        f"变更记录（{ver}）\n"
        f"1. 补充了 {dept} 的审批流程。\n"
        f"2. 更新了现场实施联系人表格。\n"
    )

    # ---- Binary files ----
    png_outer = _make_png(28, 20, (r.randint(20, 220), r.randint(20, 220), r.randint(20, 220)))
    pdf_outer = _make_pdf(code, amt1)
    png_inner = _make_png(20, 16, (r.randint(20, 220), r.randint(20, 220), r.randint(20, 220)))

    # ---- Junk payloads ----
    thumbs_bytes = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(r.randrange(256) for _ in range(96))
    apple_double = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        " + bytes(r.randrange(256) for _ in range(48))

    # ---- Encode text bytes and assert non-ambiguity ----
    b_req = t_req.replace("\n", "\r\n").encode("gb18030")
    _assert_not_utf8(b_req, "需求说明.txt")
    _assert_not_gbk(b_req, "需求说明.txt")

    b_minutes = t_minutes.encode("utf-8")
    b_clients = t_clients_csv.replace("\n", "\r\n").encode("gbk")
    _assert_not_utf8(b_clients, "客户清单.csv")

    b_confirm = t_confirm_utf8.encode("utf-8")
    b_expense = t_expense_csv.replace("\n", "\r\n").encode("gbk")
    _assert_not_utf8(b_expense, "报销明细.csv")

    b_reconcile = b"\xff\xfe" + t_reconcile_u16.replace("\n", "\r\n").encode("utf-16-le")
    b_handover = b"\xff\xfe" + t_handover_u16.replace("\n", "\r\n").encode("utf-16-le")

    b_design = t_design_gbk.replace("\n", "\r\n").encode("gbk")
    _assert_not_utf8(b_design, "设计版本说明")

    b_inner_contract = t_inner_contract.replace("\n", "\r\n").encode("gb18030")
    _assert_not_utf8(b_inner_contract, "合同条款.txt")
    _assert_not_gbk(b_inner_contract, "合同条款.txt")

    b_inner_contacts = t_inner_contacts_csv.replace("\n", "\r\n").encode("gb18030")
    _assert_not_utf8(b_inner_contacts, "联系人.csv")
    _assert_not_gbk(b_inner_contacts, "联系人.csv")

    b_inner_check = t_inner_check_utf8.encode("utf-8")
    b_inner_changelog = b"\xff\xfe" + t_inner_changelog_u16.replace("\n", "\r\n").encode("utf-16-le")

    # ---- Construct filenames ----
    fn_handover = f"人员档案/{staff_a}_交接记录.txt"
    fn_confirm = f"项目资料/确认清单_✅定稿.txt"
    fn_design = f"设计稿/版本说明_📌{ver}.txt"
    fn_inner_contacts = f"补充材料/联系人_{rare3}.csv"
    fn_inner_check = "补充材料/核对表_📌.txt"

    for nm in (fn_handover, fn_confirm, fn_design, fn_inner_contacts, fn_inner_check):
        _assert_nfc_eq_nfd(nm)

    # Verify GB18030-only filenames fail pure GBK decoding
    raw_handover = _encode_gb18030_name(fn_handover)
    _assert_not_gbk(raw_handover, fn_handover)
    raw_inner_contacts = _encode_gb18030_name(fn_inner_contacts)
    _assert_not_gbk(raw_inner_contacts, fn_inner_contacts)

    # ---- Build inner 附件.zip ----
    inner_entries = [
        (_encode_gb18030_name("补充材料/"), b"", False, True),
        (_encode_gb18030_name("补充材料/合同条款.txt"), b_inner_contract, False, False),
        (raw_inner_contacts, b_inner_contacts, False, False),
        (fn_inner_check.encode("utf-8"), b_inner_check, True, False),
        (_encode_gb18030_name("变更记录.txt"), b_inner_changelog, False, False),
        (_encode_gb18030_name("示意图.png"), png_inner, False, False),
        (b"Thumbs.db", thumbs_bytes, False, False),
    ]
    inner_zip_bytes = _make_zip(inner_entries)

    # ---- Build outer 资料.zip ----
    outer_entries = [
        (_encode_gb18030_name("项目资料/"), b"", False, True),
        (_encode_gb18030_name("财务/"), b"", False, True),
        (_encode_gb18030_name("人员档案/"), b"", False, True),
        (_encode_gb18030_name("设计稿/"), b"", False, True),
        (_encode_gb18030_name("项目资料/需求说明.txt"), b_req, False, False),
        (_encode_gb18030_name("项目资料/会议纪要.txt"), b_minutes, False, False),
        (_encode_gb18030_name("项目资料/客户清单.csv"), b_clients, False, False),
        (_encode_gb18030_name("项目资料/架构图.png"), png_outer, False, False),
        (fn_confirm.encode("utf-8"), b_confirm, True, False),
        (_encode_gb18030_name("财务/报销明细.csv"), b_expense, False, False),
        (_encode_gb18030_name("财务/审批回执.pdf"), pdf_outer, False, False),
        (_encode_gb18030_name("财务\\对账备忘.txt", allow_backslash=True), b_reconcile, False, False),
        (raw_handover, b_handover, False, False),
        (fn_design.encode("utf-8"), b_design, True, False),
        (_encode_gb18030_name("附件.zip"), inner_zip_bytes, False, False),
        (b"Thumbs.db", thumbs_bytes, False, False),
        (_encode_gb18030_name("项目资料/Thumbs.db"), thumbs_bytes, False, False),
        (b"__MACOSX/", b"", True, True),
        ("__MACOSX/项目资料/._需求说明.txt".encode("utf-8"), apple_double, True, False),
    ]
    outer_zip_bytes = _make_zip(outer_entries)

    # ---- Constructive ground truth under 解压/ ----
    text_files = {
        "项目资料/需求说明.txt": t_req,
        "项目资料/会议纪要.txt": t_minutes,
        "项目资料/客户清单.csv": t_clients_csv,
        fn_confirm: t_confirm_utf8,
        "财务/报销明细.csv": t_expense_csv,
        "财务/对账备忘.txt": t_reconcile_u16,
        fn_handover: t_handover_u16,
        fn_design: t_design_gbk,
        "附件/补充材料/合同条款.txt": t_inner_contract,
        f"附件/{fn_inner_contacts}": t_inner_contacts_csv,
        f"附件/{fn_inner_check}": t_inner_check_utf8,
        "附件/变更记录.txt": t_inner_changelog_u16,
    }
    binary_files = {
        "项目资料/架构图.png": hashlib.sha256(png_outer).hexdigest(),
        "财务/审批回执.pdf": hashlib.sha256(pdf_outer).hexdigest(),
        "附件/示意图.png": hashlib.sha256(png_inner).hexdigest(),
    }

    return {
        "zip_bytes": outer_zip_bytes,
        "zip_sha256": hashlib.sha256(outer_zip_bytes).hexdigest(),
        "text_files": text_files,
        "binary_files": binary_files,
    }


def render(workdir: Path, seed: int) -> None:
    spec = _build_spec(seed)
    write(workdir / "收到的文件" / "资料.zip", spec["zip_bytes"])


def truth(seed: int) -> dict:
    spec = _build_spec(seed)
    return {
        "zip_sha256": spec["zip_sha256"],
        "text_files": spec["text_files"],
        "binary_files": spec["binary_files"],
    }
