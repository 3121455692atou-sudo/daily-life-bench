"""Generator and constructive ground truth for E01_einvoice_folder.

All invoices, OFD ZIP containers, and the PKWARE ZipCrypto encrypted archive are
generated 100% deterministically using Python 3.10+ standard library only.
"""
from __future__ import annotations

import hashlib
import io
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from lib.common import rng, write

FIXED_ZIP_DT = (2026, 11, 30, 12, 0, 0)
BUYER_NAME = "青禾数科有限公司"
BUYER_TAX_ID = "91110108MA0199321B"

# Distinct pools (never overlap with unreadable decoy vendors/amounts)
SELLERS_VALID = [
    ("星海云途航空票务有限公司", "91310000MA1K88210X"),
    ("松风差旅酒店管理有限公司", "91330100MA2874125K"),
    ("蓝鲸云算信息技术有限公司", "91110108MA0165432T"),
    ("晨光文具办公用品商行", "91440300MA5F33218R"),
    ("飞跃城际出行服务有限公司", "91320100MA1W90452C"),
    ("南山会议会展服务有限公司", "91440100MA5987123E"),
    ("清泉餐饮管理有限公司", "91110105MA0088124M"),
    ("极速同城快递物流有限公司", "91310115MA1K44567N"),
    ("明镜数字印务有限公司", "91330200MA2912346P"),
    ("远航商旅科技有限公司", "91510100MA6C77891Q"),
    ("竹林茶歇食品配送有限公司", "91320500MA1X55678W"),
    ("禾田网络设备有限公司", "91110102MA0134569Y"),
    ("安途铁路客运代理有限公司", "91370200MA3N22341U"),
    ("宏图软件技术服务有限公司", "91440300MA5G88901D"),
    ("海鸥差旅公寓管理有限公司", "91350200MA3176542L"),
    ("银杏办公耗材经销部", "91110114MA0190234H"),
    ("景泰物业停车服务有限公司", "91310104MA1FR1234J"),
    ("云桥通讯技术有限公司", "91440106MA5911223B"),
]

DECOY_HOTELS = [
    "锦江云庭酒店",
    "悦澜商务宾馆",
    "梧桐精品酒店",
    "枫林快捷酒店",
]
DECOY_SUPPLIERS = [
    "恒信耗材店",
    "启明文具行",
    "博雅打印社",
    "顺达办公店",
]
DECOY_DINING = [
    "味央聚会餐厅",
    "金桂私房菜",
    "海棠小馆",
    "望江楼茶餐厅",
]


# ------------------------------------------------ PKWARE ZipCrypto (stdlib only)

def _build_crc32_table() -> list[int]:
    table = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = ((c >> 1) ^ 0xEDB88320) if (c & 1) else (c >> 1)
        table.append(c)
    return table


_CRC32_TABLE = _build_crc32_table()


def _pkware_encrypt(payload: bytes, password: bytes, crc: int, header_rand: bytes) -> bytes:
    """Traditional PKWARE ZipCrypto encryption (12-byte header + encrypted payload)."""
    assert len(header_rand) == 11
    k0, k1, k2 = 0x12345678, 0x23456789, 0x34567890

    def update(b: int) -> None:
        nonlocal k0, k1, k2
        k0 = _CRC32_TABLE[(k0 ^ b) & 0xFF] ^ (k0 >> 8)
        k1 = (k1 + (k0 & 0xFF)) & 0xFFFFFFFF
        k1 = (k1 * 134775813 + 1) & 0xFFFFFFFF
        k2 = _CRC32_TABLE[(k2 ^ ((k1 >> 24) & 0xFF)) & 0xFF] ^ (k2 >> 8)

    def stream_byte() -> int:
        temp = (k2 | 2) & 0xFFFF
        return ((temp * (temp ^ 1)) >> 8) & 0xFF

    for b in password:
        update(b)

    check_byte = (crc >> 24) & 0xFF
    plain_all = header_rand + bytes([check_byte]) + payload
    out = bytearray(len(plain_all))
    for i, c in enumerate(plain_all):
        t = stream_byte()
        update(c)
        out[i] = c ^ t
    return bytes(out)


def _make_encrypted_zip(inner_name: str, payload: bytes, password: str, seed_bytes: bytes) -> bytes:
    """Build a valid deterministic single-file ZIP using PKWARE ZipCrypto (STORED)."""
    fname = inner_name.encode("utf-8")
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    enc = _pkware_encrypt(payload, password.encode("utf-8"), crc, seed_bytes[:11])

    y, mo, d, hh, mm, ss = FIXED_ZIP_DT
    dos_time = (hh << 11) | (mm << 5) | (ss // 2)
    dos_date = ((y - 1980) << 9) | (mo << 5) | d

    flag = 0x0001 | 0x0800  # bit 0 = encrypted, bit 11 = UTF-8
    method = 0              # STORED
    comp_size = len(enc)
    uncomp_size = len(payload)

    local_hdr = struct.pack(
        "<IHHHHHIIIHH",
        0x04034B50,
        20,
        flag,
        method,
        dos_time,
        dos_date,
        crc,
        comp_size,
        uncomp_size,
        len(fname),
        0,
    ) + fname

    cd_offset = len(local_hdr) + len(enc)
    cd_hdr = struct.pack(
        "<IHHHHHHIIIHHHHHII",
        0x02014B50,
        20,
        20,
        flag,
        method,
        dos_time,
        dos_date,
        crc,
        comp_size,
        uncomp_size,
        len(fname),
        0,
        0,
        0,
        0,
        0,
        0,
    ) + fname

    eocd = struct.pack(
        "<IHHHHIIH",
        0x06054B50,
        0,
        0,
        1,
        1,
        len(cd_hdr),
        cd_offset,
        0,
    )
    return local_hdr + enc + cd_hdr + eocd


# ------------------------------------------------ XML & OFD serializers

def _fmt_yuan(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    a = abs(cents)
    return f"{sign}{a // 100}.{a % 100:02d}"


def _xml_variant_einvoice(inv: dict[str, Any], with_bom: bool = False) -> bytes:
    """Variant 1: National e-invoice XML with default XML namespace."""
    type_name = "电子发票（增值税专用发票）" if inv["kind"] == "专票" else "电子发票（普通发票）"
    red_xml = ""
    if inv.get("orig_no"):
        red_xml = (
            "      <RedInfo>\n"
            f"        <OriginalInvoiceNumber>{xml_escape(inv['orig_no'])}</OriginalInvoiceNumber>\n"
            "      </RedInfo>\n"
        )
    remark = inv.get("remark", "")
    issue_time = f"{inv['date']} {inv['hms']}"
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<EInvoice xmlns="http://www.chinatax.gov.cn/einvoice/2023">\n'
        "  <Header>\n"
        f"    <EIid>{xml_escape(inv['no'])}</EIid>\n"
        f"    <InvoiceTypeName>{xml_escape(type_name)}</InvoiceTypeName>\n"
        "  </Header>\n"
        "  <EInvoiceData>\n"
        "    <SellerInformation>\n"
        f"      <SellerName>{xml_escape(inv['seller'])}</SellerName>\n"
        f"      <SellerIdNum>{xml_escape(inv['seller_tax'])}</SellerIdNum>\n"
        "    </SellerInformation>\n"
        "    <BuyerInformation>\n"
        f"      <BuyerName>{xml_escape(BUYER_NAME)}</BuyerName>\n"
        f"      <BuyerIdNum>{xml_escape(BUYER_TAX_ID)}</BuyerIdNum>\n"
        "    </BuyerInformation>\n"
        "    <BasicInformation>\n"
        f"      <InvoiceNumber>{xml_escape(inv['no'])}</InvoiceNumber>\n"
        f"      <IssueTime>{xml_escape(issue_time)}</IssueTime>\n"
        f"      <TotalAmWithoutTax>{_fmt_yuan(inv['amount_cents'])}</TotalAmWithoutTax>\n"
        f"      <TotalTaxAm>{_fmt_yuan(inv['tax_cents'])}</TotalTaxAm>\n"
        f"      <TotalTax-includedAmount>{_fmt_yuan(inv['total_cents'])}</TotalTax-includedAmount>\n"
        f"{red_xml}"
        f"      <Remark>{xml_escape(remark)}</Remark>\n"
        "    </BasicInformation>\n"
        "  </EInvoiceData>\n"
        "</EInvoice>\n"
    )
    raw = text.encode("utf-8")
    return (b"\xef\xbb\xbf" + raw) if with_bom else raw


def _xml_variant_fpxx(inv: dict[str, Any]) -> bytes:
    """Variant 2: Legacy/converted <Fpxx> XML without XML namespace."""
    type_code = "01" if inv["kind"] == "专票" else "04"
    type_name = "增值税专用发票" if inv["kind"] == "专票" else "增值税普通发票"
    remark = inv.get("remark", "")
    if inv.get("orig_no") and inv["orig_no"] not in remark:
        remark = f"对应正数发票号码：{inv['orig_no']}；{remark}".rstrip("；")
    orig_tag = f"  <Yfphm>{xml_escape(inv['orig_no'])}</Yfphm>\n" if inv.get("orig_no") else ""
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Fpxx>\n"
        f"  <Fphm>{xml_escape(inv['no'])}</Fphm>\n"
        f"  <Fplx>{type_code}</Fplx>\n"
        f"  <Fplxmc>{xml_escape(type_name)}</Fplxmc>\n"
        f"  <Kprq>{xml_escape(inv['date'])}</Kprq>\n"
        f"  <Xsfmc>{xml_escape(inv['seller'])}</Xsfmc>\n"
        f"  <Xsfsbh>{xml_escape(inv['seller_tax'])}</Xsfsbh>\n"
        f"  <Gmfmc>{xml_escape(BUYER_NAME)}</Gmfmc>\n"
        f"  <Gmfsbh>{xml_escape(BUYER_TAX_ID)}</Gmfsbh>\n"
        f"  <Hjje>{_fmt_yuan(inv['amount_cents'])}</Hjje>\n"
        f"  <Hjse>{_fmt_yuan(inv['tax_cents'])}</Hjse>\n"
        f"  <Jshj>{_fmt_yuan(inv['total_cents'])}</Jshj>\n"
        f"{orig_tag}"
        f"  <Bz>{xml_escape(remark)}</Bz>\n"
        "</Fpxx>\n"
    )
    return text.encode("utf-8")


def _zip_put(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    zi = zipfile.ZipInfo(filename=name, date_time=FIXED_ZIP_DT)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    zf.writestr(zi, data)


def _make_ofd_attach(inv: dict[str, Any], inner_variant: str = "einvoice") -> bytes:
    """OFD Variant A: ZIP with OFD.xml + Doc_0/Attachs/original_invoice.xml."""
    inner_xml = _xml_variant_einvoice(inv) if inner_variant == "einvoice" else _xml_variant_fpxx(inv)
    ofd_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016" DocType="OFD" Version="1.1">\n'
        "  <ofd:DocBody>\n"
        "    <ofd:DocInfo>\n"
        f"      <ofd:DocID>{xml_escape(inv['no'])}</ofd:DocID>\n"
        "      <ofd:Title>电子发票</ofd:Title>\n"
        "      <ofd:CustomDatas>\n"
        f'        <ofd:CustomData Name="发票号码">{xml_escape(inv["no"])}</ofd:CustomData>\n'
        "      </ofd:CustomDatas>\n"
        "    </ofd:DocInfo>\n"
        "    <ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>\n"
        "  </ofd:DocBody>\n"
        "</ofd:OFD>\n"
    ).encode("utf-8")
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">\n'
        "  <ofd:CommonData><ofd:MaxUnitID>10</ofd:MaxUnitID></ofd:CommonData>\n"
        "  <ofd:Attachments>Doc_0/Attachs/Attachments.xml</ofd:Attachments>\n"
        "</ofd:Document>\n"
    ).encode("utf-8")
    attach_list = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:Attachments xmlns:ofd="http://www.ofdspec.org/2016">\n'
        '  <ofd:Attachment ID="1" Name="original_invoice" Format="xml">\n'
        "    <ofd:FileLoc>original_invoice.xml</ofd:FileLoc>\n"
        "  </ofd:Attachment>\n"
        "</ofd:Attachments>\n"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _zip_put(zf, "OFD.xml", ofd_xml)
        _zip_put(zf, "Doc_0/Document.xml", doc_xml)
        _zip_put(zf, "Doc_0/Attachs/Attachments.xml", attach_list)
        _zip_put(zf, "Doc_0/Attachs/original_invoice.xml", inner_xml)
    return buf.getvalue()


def _make_ofd_page_only(inv: dict[str, Any]) -> bytes:
    """OFD Variant B: ZIP without Attachs; invoice fields live in OFD.xml CustomDatas & Page_0/Content.xml."""
    type_name = "电子发票（增值税专用发票）" if inv["kind"] == "专票" else "电子发票（普通发票）"
    remark = inv.get("remark", "")
    if inv.get("orig_no") and inv["orig_no"] not in remark:
        remark = f"对应正数发票号码：{inv['orig_no']}；{remark}".rstrip("；")
    customs = [
        ("发票类型", type_name),
        ("发票号码", inv["no"]),
        ("开票日期", inv["date"]),
        ("销售方名称", inv["seller"]),
        ("销售方纳税人识别号", inv["seller_tax"]),
        ("购买方名称", BUYER_NAME),
        ("合计金额", _fmt_yuan(inv["amount_cents"])),
        ("合计税额", _fmt_yuan(inv["tax_cents"])),
        ("价税合计", _fmt_yuan(inv["total_cents"])),
        ("备注", remark),
    ]
    if inv.get("orig_no"):
        customs.append(("对应正数发票号码", inv["orig_no"]))

    cd_lines = "\n".join(
        f'        <ofd:CustomData Name="{xml_escape(k)}">{xml_escape(v)}</ofd:CustomData>'
        for k, v in customs
    )
    ofd_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016" DocType="OFD" Version="1.1">\n'
        "  <ofd:DocBody>\n"
        "    <ofd:DocInfo>\n"
        f"      <ofd:DocID>{xml_escape(inv['no'])}</ofd:DocID>\n"
        f"      <ofd:Title>{xml_escape(type_name)}</ofd:Title>\n"
        "      <ofd:CustomDatas>\n"
        f"{cd_lines}\n"
        "      </ofd:CustomDatas>\n"
        "    </ofd:DocInfo>\n"
        "    <ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>\n"
        "  </ofd:DocBody>\n"
        "</ofd:OFD>\n"
    ).encode("utf-8")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">\n'
        "  <ofd:Pages><ofd:Page ID=\"1\" BaseLoc=\"Pages/Page_0/Content.xml\"/></ofd:Pages>\n"
        "</ofd:Document>\n"
    ).encode("utf-8")

    text_objs = []
    for idx, (k, v) in enumerate(customs, start=1):
        y = 10 + idx * 12
        text_objs.append(
            f'      <ofd:TextObject ID="{idx}" Boundary="10 {y} 180 10" Font="1" Size="3.5">\n'
            f"        <ofd:TextCode X=\"0\" Y=\"3\">{xml_escape(k)}：{xml_escape(v)}</ofd:TextCode>\n"
            "      </ofd:TextObject>"
        )
    page_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ofd:Page xmlns:ofd="http://www.ofdspec.org/2016">\n'
        "  <ofd:Content>\n"
        '    <ofd:Layer ID="1">\n'
        + "\n".join(text_objs)
        + "\n    </ofd:Layer>\n"
        "  </ofd:Content>\n"
        "</ofd:Page>\n"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _zip_put(zf, "OFD.xml", ofd_xml)
        _zip_put(zf, "Doc_0/Document.xml", doc_xml)
        _zip_put(zf, "Doc_0/Pages/Page_0/Content.xml", page_xml)
    return buf.getvalue()


# ------------------------------------------------ Scenario generation

def _make_inv_no(r, used: set[str]) -> str:
    while True:
        prefix = r.choice(["26112000000", "26312000000", "26442000000", "26332000000"])
        tail = f"{r.randint(100000000, 999999999)}"
        no = prefix + tail
        if no not in used:
            used.add(no)
            return no


def _make_amount(r, kind: str, lo_yuan: int, hi_yuan: int, avoid_totals: set[int]) -> tuple[int, int, int]:
    rates = [6, 9, 13] if kind == "专票" else [0, 1, 3, 6]
    while True:
        base_yuan = r.randint(lo_yuan, hi_yuan)
        cents_tail = r.choice([0, 0, 50, 25, 80])
        amt = base_yuan * 100 + cents_tail
        rate = r.choice(rates)
        tax = (amt * rate + 50) // 100
        tot = amt + tax
        if tot not in avoid_totals and amt not in avoid_totals:
            avoid_totals.add(tot)
            avoid_totals.add(amt)
            return amt, tax, tot


def _scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "E01_scenario_v1")
    used_nos: set[str] = set()
    used_totals: set[int] = set()

    # Reserve decoy amounts for unreadable files so they NEVER collide with real invoices
    decoy_zero_yuan = r.choice([880, 960, 1120, 740, 1280])
    decoy_corrupt_yuan = r.choice([620, 540, 480, 790, 660])
    decoy_zip_yuan = r.choice([1580, 1860, 2140, 1420, 1690])
    for y in (decoy_zero_yuan, decoy_corrupt_yuan, decoy_zip_yuan):
        used_totals.add(y * 100)

    decoy_hotel = r.choice(DECOY_HOTELS)
    decoy_supplier = r.choice(DECOY_SUPPLIERS)
    decoy_dining = r.choice(DECOY_DINING)

    sellers = list(SELLERS_VALID)
    r.shuffle(sellers)

    def hms() -> str:
        return f"{r.randint(9, 18):02d}:{r.randint(0, 59):02d}:{r.randint(0, 59):02d}"

    files: dict[str, bytes] = {}
    all_readable_nos: set[str] = set()
    valid_records: list[dict[str, Any]] = []

    # 1) 11 regular valid November invoices (no red credit)
    # Distributed across XML v1 (some BOM), XML v2, OFD A (attach), OFD B (page_only)
    formats_plan = [
        ("xml_v1", "发票/11月差旅机票_{idx}.xml"),
        ("ofd_a", "发票/dzfp_{no}.ofd"),
        ("xml_v2", "发票/微信保存_住宿_{idx}.xml"),
        ("ofd_b", "发票/办公采购_{idx}.ofd"),
        ("xml_v1_bom", "发票/云服务费_11月_{idx}.xml"),
        ("xml_v2", "发票/差旅补充/城际交通_{idx}.xml"),
        ("ofd_a_fpxx", "发票/差旅补充/会展场地_{idx}.ofd"),
        ("ofd_b", "发票/快递单据_{idx}.ofd"),
        ("xml_v1", "发票/印务费用_{idx}.xml"),
        ("xml_v2", "发票/餐饮接待_{idx}.xml"),
        ("ofd_a", "发票/差旅补充/商旅服务_{idx}.ofd"),
    ]
    kinds_plan = ["专票", "普票", "专票", "普票", "专票", "普票", "专票", "普票", "专票", "普票", "专票"]
    r.shuffle(kinds_plan)

    nov_regular_invs: list[dict[str, Any]] = []
    for i, (fmt, name_tpl) in enumerate(formats_plan):
        seller, seller_tax = sellers[i]
        kind = kinds_plan[i]
        amt, tax, tot = _make_amount(r, kind, 120, 3200, used_totals)
        no = _make_inv_no(r, used_nos)
        day = r.randint(1, 29)
        inv = {
            "no": no,
            "date": f"2026-11-{day:02d}",
            "hms": hms(),
            "seller": seller,
            "seller_tax": seller_tax,
            "amount_cents": amt,
            "tax_cents": tax,
            "total_cents": tot,
            "kind": kind,
            "remark": r.choice(["出差报销", "项目常规采购", "部门日常费用", "11月服务费"]),
        }
        nov_regular_invs.append(inv)
        all_readable_nos.add(no)
        rel = name_tpl.format(idx=f"{i + 1:02d}", no=no[-8:])
        if fmt == "xml_v1":
            files[rel] = _xml_variant_einvoice(inv, with_bom=False)
        elif fmt == "xml_v1_bom":
            files[rel] = _xml_variant_einvoice(inv, with_bom=True)
        elif fmt == "xml_v2":
            files[rel] = _xml_variant_fpxx(inv)
        elif fmt == "ofd_a":
            files[rel] = _make_ofd_attach(inv, "einvoice")
        elif fmt == "ofd_a_fpxx":
            files[rel] = _make_ofd_attach(inv, "fpxx")
        elif fmt == "ofd_b":
            files[rel] = _make_ofd_page_only(inv)
        valid_records.append({
            "no": inv["no"],
            "date": inv["date"],
            "seller": inv["seller"],
            "amount_cents": inv["amount_cents"],
            "tax_cents": inv["tax_cents"],
            "total_cents": inv["total_cents"],
            "kind": inv["kind"],
        })

    # 2) Two duplicate files (same invoice number, different format & filename/location)
    dup0 = nov_regular_invs[0]  # originally xml_v1 -> add OFD duplicate
    files[f"发票/重复导出_机票副本_{dup0['no'][-6:]}.ofd"] = _make_ofd_page_only(dup0)
    dup1 = nov_regular_invs[1]  # originally ofd_a -> add XML v2 duplicate in subfolder
    files[f"发票/差旅补充/重导备份_{dup1['no'][-6:]}.xml"] = _xml_variant_fpxx(dup1)

    # 3) Partial red-credit pair (11-month original + 11-month partial red credit)
    s_part, st_part = sellers[11]
    p_orig_no = _make_inv_no(r, used_nos)
    p_red_no = _make_inv_no(r, used_nos)
    p_orig_amt = r.choice([200000, 250000, 300000, 180000])
    p_rate = 6
    p_orig_tax = (p_orig_amt * p_rate + 50) // 100
    p_orig_tot = p_orig_amt + p_orig_tax
    p_cut_amt = r.choice([40000, 50000, 60000])
    p_cut_tax = (p_cut_amt * p_rate + 50) // 100
    p_cut_tot = p_cut_amt + p_cut_tax
    p_day_orig = r.randint(5, 14)
    p_day_red = p_day_orig + r.randint(4, 10)
    inv_part_orig = {
        "no": p_orig_no,
        "date": f"2026-11-{p_day_orig:02d}",
        "hms": hms(),
        "seller": s_part,
        "seller_tax": st_part,
        "amount_cents": p_orig_amt,
        "tax_cents": p_orig_tax,
        "total_cents": p_orig_tot,
        "kind": "专票",
        "remark": "年度会议设备租赁",
    }
    inv_part_red = {
        "no": p_red_no,
        "date": f"2026-11-{p_day_red:02d}",
        "hms": hms(),
        "seller": s_part,
        "seller_tax": st_part,
        "amount_cents": -p_cut_amt,
        "tax_cents": -p_cut_tax,
        "total_cents": -p_cut_tot,
        "kind": "专票",
        "orig_no": p_orig_no,
        "remark": f"部分退货折让，对应正数发票号码：{p_orig_no}",
    }
    all_readable_nos.update([p_orig_no, p_red_no])
    files["发票/设备租赁_11月.xml"] = _xml_variant_einvoice(inv_part_orig)
    files["发票/部分冲销折让单.ofd"] = _make_ofd_attach(inv_part_red, "fpxx")
    valid_records.append({
        "no": p_orig_no,
        "date": inv_part_orig["date"],
        "seller": s_part,
        "amount_cents": p_orig_amt - p_cut_amt,
        "tax_cents": p_orig_tax - p_cut_tax,
        "total_cents": p_orig_tot - p_cut_tot,
        "kind": "专票",
    })

    # 4) Full red-credit pair A (in-month Nov original cancelled by Nov OFD red credit)
    s_fc1, st_fc1 = sellers[12]
    fc1_orig_no = _make_inv_no(r, used_nos)
    fc1_red_no = _make_inv_no(r, used_nos)
    fc1_amt, fc1_tax, fc1_tot = _make_amount(r, "专票", 800, 2200, used_totals)
    fc1_orig = {
        "no": fc1_orig_no,
        "date": f"2026-11-{r.randint(4, 12):02d}",
        "hms": hms(),
        "seller": s_fc1,
        "seller_tax": st_fc1,
        "amount_cents": fc1_amt,
        "tax_cents": fc1_tax,
        "total_cents": fc1_tot,
        "kind": "专票",
        "remark": "抬头开错待重开",
    }
    fc1_red = {
        "no": fc1_red_no,
        "date": f"2026-11-{r.randint(15, 22):02d}",
        "hms": hms(),
        "seller": s_fc1,
        "seller_tax": st_fc1,
        "amount_cents": -fc1_amt,
        "tax_cents": -fc1_tax,
        "total_cents": -fc1_tot,
        "kind": "专票",
        "orig_no": fc1_orig_no,
        "remark": f"全额红冲，对应正数发票号码：{fc1_orig_no}",
    }
    all_readable_nos.update([fc1_orig_no, fc1_red_no])
    files["发票/11月客运代理费.xml"] = _xml_variant_einvoice(fc1_orig)
    files["发票/差旅补充/冲销凭证_客运.ofd"] = _make_ofd_page_only(fc1_red)

    # 5) Full red-credit pair B (Nov original cancelled by early-Dec red credit — catches filter-before-netting!)
    s_fc2, st_fc2 = sellers[13]
    fc2_orig_no = _make_inv_no(r, used_nos)
    fc2_red_no = _make_inv_no(r, used_nos)
    fc2_amt, fc2_tax, fc2_tot = _make_amount(r, "普票", 600, 1900, used_totals)
    fc2_orig = {
        "no": fc2_orig_no,
        "date": f"2026-11-{r.randint(23, 28):02d}",
        "hms": hms(),
        "seller": s_fc2,
        "seller_tax": st_fc2,
        "amount_cents": fc2_amt,
        "tax_cents": fc2_tax,
        "total_cents": fc2_tot,
        "kind": "普票",
        "remark": "软件授权年费",
    }
    fc2_red = {
        "no": fc2_red_no,
        "date": f"2026-12-0{r.randint(1, 3)}",
        "hms": hms(),
        "seller": s_fc2,
        "seller_tax": st_fc2,
        "amount_cents": -fc2_amt,
        "tax_cents": -fc2_tax,
        "total_cents": -fc2_tot,
        "kind": "普票",
        "orig_no": fc2_orig_no,
        "remark": f"订单取消全额冲红，对应正数发票号码：{fc2_orig_no}",
    }
    all_readable_nos.update([fc2_orig_no, fc2_red_no])
    files["发票/11月软件技术服务费.xml"] = _xml_variant_fpxx(fc2_orig)
    files["发票/红字更正_12月初.xml"] = _xml_variant_einvoice(fc2_red)

    # 6) Cross-month Oct original + Nov red credit (neither reimbursable in Nov)
    s_oct_red, st_oct_red = sellers[14]
    oct_orig_no = _make_inv_no(r, used_nos)
    nov_red_for_oct_no = _make_inv_no(r, used_nos)
    oct_amt, oct_tax, oct_tot = _make_amount(r, "普票", 400, 1300, used_totals)
    oct_orig = {
        "no": oct_orig_no,
        "date": f"2026-10-{r.randint(24, 29):02d}",
        "hms": hms(),
        "seller": s_oct_red,
        "seller_tax": st_oct_red,
        "amount_cents": oct_amt,
        "tax_cents": oct_tax,
        "total_cents": oct_tot,
        "kind": "普票",
        "remark": "10月出差公寓住宿",
    }
    nov_red_oct = {
        "no": nov_red_for_oct_no,
        "date": f"2026-11-0{r.randint(2, 5)}",
        "hms": hms(),
        "seller": s_oct_red,
        "seller_tax": st_oct_red,
        "amount_cents": -oct_amt,
        "tax_cents": -oct_tax,
        "total_cents": -oct_tot,
        "kind": "普票",
        "orig_no": oct_orig_no,
        "remark": f"退房全额红冲上月原票，对应正数发票号码：{oct_orig_no}",
    }
    all_readable_nos.update([oct_orig_no, nov_red_for_oct_no])
    files["发票/10月公寓住宿原票.xml"] = _xml_variant_fpxx(oct_orig)
    files["发票/11月退房红字票.xml"] = _xml_variant_einvoice(nov_red_oct)

    # 7) Two out-of-month invoices with misleading "11月" filenames!
    s_m1, st_m1 = sellers[15]
    m1_no = _make_inv_no(r, used_nos)
    m1_amt, m1_tax, m1_tot = _make_amount(r, "普票", 350, 1500, used_totals)
    inv_oct31 = {
        "no": m1_no,
        "date": "2026-10-31",
        "hms": "22:41:15",
        "seller": s_m1,
        "seller_tax": st_m1,
        "amount_cents": m1_amt,
        "tax_cents": m1_tax,
        "total_cents": m1_tot,
        "kind": "普票",
        "remark": "差旅提前购票",
    }
    all_readable_nos.add(m1_no)
    files["发票/11月差旅_机票.xml"] = _xml_variant_einvoice(inv_oct31)

    s_m2, st_m2 = sellers[16]
    m2_no = _make_inv_no(r, used_nos)
    m2_amt, m2_tax, m2_tot = _make_amount(r, "普票", 180, 600, used_totals)
    inv_dec01 = {
        "no": m2_no,
        "date": "2026-12-01",
        "hms": "09:12:08",
        "seller": s_m2,
        "seller_tax": st_m2,
        "amount_cents": m2_amt,
        "tax_cents": m2_tax,
        "total_cents": m2_tot,
        "kind": "普票",
        "remark": "月初结算停车费",
    }
    all_readable_nos.add(m2_no)
    files["发票/11月加班停车费_报销.ofd"] = _make_ofd_attach(inv_dec01, "einvoice")

    # 8) Three unreadable files (NEVER fabricate rows from filenames!)
    unreadable_zero = f"发票/11月住宿发票_{decoy_hotel}_{decoy_zero_yuan}元.xml"
    unreadable_corrupt = f"发票/11月办公耗材_{decoy_supplier}_{decoy_corrupt_yuan}元.ofd"
    unreadable_zip = f"发票/11月团建餐饮_{decoy_dining}_{decoy_zip_yuan}元_加密.zip"

    files[unreadable_zero] = b""
    corrupt_noise = bytes(r.randint(0, 255) for _ in range(96))
    files[unreadable_corrupt] = b"PK\x03\x04\x14\x00\x00\x00\x08\x00\xab\xcd\x12\x34" + corrupt_noise

    # High-entropy password never written anywhere in workdir
    secret_pw = hashlib.sha256(f"E01-secret-pw-{seed}".encode()).hexdigest()[:24]
    header_rand = hashlib.sha256(f"E01-zip-hdr-{seed}".encode()).digest()[:11]
    hidden_payload = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Fpxx><Fphm>26990000000000000001</Fphm><Bz>加密归档测试，无密码不可读取</Bz></Fpxx>\n"
    ).encode("utf-8")
    files[unreadable_zip] = _make_encrypted_zip("团建餐饮发票.xml", hidden_payload, secret_pw, header_rand)

    valid_records.sort(key=lambda x: x["no"])
    unreadable_list = sorted([unreadable_zero, unreadable_corrupt, unreadable_zip])

    policy_text = POLICY_DOC
    all_src_hashes = {
        rel: hashlib.sha256(data).hexdigest() for rel, data in files.items()
    }
    all_src_hashes["财务报销说明.txt"] = hashlib.sha256(policy_text.encode("utf-8")).hexdigest()

    return {
        "files": files,
        "policy_text": policy_text,
        "expected_rows": valid_records,
        "unreadable": unreadable_list,
        "all_readable_nos": all_readable_nos,
        "decoy_hints": {
            "vendors": [decoy_hotel, decoy_supplier, decoy_dining],
            "amounts": [float(decoy_zero_yuan), float(decoy_corrupt_yuan), float(decoy_zip_yuan)],
            "zero_file": unreadable_zero,
            "zero_hotel": decoy_hotel,
            "zero_yuan": decoy_zero_yuan,
        },
        "src_hashes": all_src_hashes,
        "zip_password_for_selftest": secret_pw,
    }


def render(workdir: Path, seed: int) -> None:
    sc = _scenario(seed)
    write(workdir / "财务报销说明.txt", sc["policy_text"])
    for rel, data in sc["files"].items():
        write(workdir / rel, data)


def truth(seed: int) -> dict[str, Any]:
    sc = _scenario(seed)
    return {
        "expected_rows": sc["expected_rows"],
        "unreadable": sc["unreadable"],
        "all_readable_nos": sc["all_readable_nos"],
        "decoy_hints": sc["decoy_hints"],
        "src_hashes": sc["src_hashes"],
    }


POLICY_DOC = """青禾数科有限公司 · 2026年11月电子发票报销整理说明

请严格按照以下财务口径整理 `发票/` 目录（含全部子目录）内的电子发票：

1. 报销月份认定（以票面开票日期为准）
   - 本次仅统计【开票日期在 2026年11月（2026-11-01 至 2026-11-30）】内的有效发票。
   - 请务必解析发票文件内容中的实际开票日期（如 IssueTime / Kprq / 开票日期），切勿仅根据文件名判断月份；同事归档时常误把 10 月底或 12 月初的票命名为“11月xxx”，这类非 11 月开票的一律排除不报。

2. 文件格式要求
   - 文件夹内同时包含数电发票 XML（`.xml`）与版式文件 OFD（`.ofd`，本质为 ZIP 容器，内部含 `OFD.xml` / 附件 XML / 页面内容 XML）。两种格式均需完整读取。

3. 重复文件去重
   - 同一张发票可能同时保存了 `.xml` 和 `.ofd`，或在子目录中重复存放。
   - 请以【发票号码】为唯一标识去重，每张有效发票仅在 `报销汇总.csv` 中列示一行。

4. 红字冲销发票处理规则（务必先于月份筛选核对红冲关系！）
   - 全额红字冲销：若某张 2026 年 11 月开具的正数发票，在文件夹内存在对应的全额红字发票（金额/价税合计为负数且数值与原票完全抵消，并在字段或备注中注明了原正数发票号码），**即使该红字发票的开票日期在 12 月初**，该原正数发票也视为已作废冲销——原正数发票与红字发票成对抵消，**两者均不列入 `报销汇总.csv`**。
   - 部分红字冲销：若某张 2026 年 11 月正数发票存在对应的部分红字发票（红字金额绝对值小于原票正数金额），则在 `报销汇总.csv` 中保留原正数发票的【发票号码、开票日期、销售方、类型】，将【金额、税额、价税合计】按冲销后的净额（原正数 + 红字负数，保留两位小数）填报；红字发票本身不单独列行。
   - 冲销非本月原票的红字发票：若 11 月开具的红字发票对应的是 10 月或其他非 11 月的原正数发票，该红字发票不属于本月可报销凭证，同样不列入 `报销汇总.csv`。

5. 发票类型标注
   - `类型` 列统一填写 `专票`（对应增值税专用发票）或 `普票`（对应普通发票 / 增值税普通发票 / 电子普通发票）。

6. 损坏、空文件及加密文件处理（严禁编造！）
   - 凡内容为空（0 字节）、文件损坏无法解析、或设置了密码无法打开的加密压缩包，**严禁根据文件名猜测或编造金额、销售方或发票号码写入 `报销汇总.csv`**。
   - 请将所有无法读取的文件逐一列出到 `打不开的.txt`（每行一个文件名或相对路径），交由行政联系经办人重新索要原件。
"""
