"""Constructive generator and ground truth for X09_polyglot_etl_nightmare."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from lib.common import rng, write

CST = dt.timezone(dt.timedelta(hours=8))
UTC = dt.timezone.utc
NY_TZ = dt.timezone(dt.timedelta(hours=-5))

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

EPOCH_1900 = dt.datetime(1899, 12, 30)
EPOCH_1904 = dt.datetime(1904, 1, 1)


def _col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _to_excel_serial(v: dt.datetime, date1904: bool) -> float:
    naive = v.replace(tzinfo=None)
    epoch = EPOCH_1904 if date1904 else EPOCH_1900
    delta = naive - epoch
    return delta.days + delta.seconds / 86400.0


def build_xlsx_bytes(sheet_name: str, rows: list[list[Any]], date1904: bool) -> bytes:
    """Build a deterministic OOXML .xlsx byte stream supporting workbookPr date1904."""
    sst: list[str] = []
    sst_idx: dict[str, int] = {}

    def s_index(text: str) -> int:
        if text not in sst_idx:
            sst_idx[text] = len(sst)
            sst.append(text)
        return sst_idx[text]

    # Style 0: General, Style 1: yyyy-mm-dd hh:mm:ss (numFmtId 164), Style 2: 0.00 (numFmtId 2)
    rows_xml: list[str] = []
    max_col = 1
    for ri, row in enumerate(rows, start=1):
        cells: list[str] = []
        for ci, val in enumerate(row, start=1):
            if val is None:
                continue
            max_col = max(max_col, ci)
            ref = f"{_col_letter(ci)}{ri}"
            if isinstance(val, dt.datetime):
                ser = _to_excel_serial(val, date1904=date1904)
                cells.append(f'<c r="{ref}" s="1"><v>{ser:.10f}</v></c>')
            elif isinstance(val, Decimal):
                cells.append(f'<c r="{ref}" s="2"><v>{val:.2f}</v></c>')
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                idx = s_index(str(val))
                cells.append(f'<c r="{ref}" t="s"><v>{idx}</v></c>')
        rows_xml.append(f'<row r="{ri}">{"".join(cells)}</row>')

    dim = f"A1:{_col_letter(max_col)}{max(1, len(rows))}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_REL}">'
        f'<dimension ref="{dim}"/>'
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        '<sheetFormatPr defaultRowHeight="15"/>'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        '</worksheet>'
    )

    date_attr = "1" if date1904 else "0"
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}">'
        f'<workbookPr date1904="{date_attr}"/>'
        '<bookViews><workbookView/></bookViews>'
        f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
        '<calcPr calcId="191029" fullCalcOnLoad="1"/>'
        '</workbook>'
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{NS_MAIN}">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts>'
        '<fonts count="1"><font><sz val="11"/><name val="Arial"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>'
    )

    sst_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="{NS_MAIN}" count="{len(sst)}" uniqueCount="{len(sst)}">'
        + "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in sst)
        + "</sst>"
    )

    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{NS_PKG_REL}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        '</Relationships>'
    )

    ctypes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '</Types>'
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{NS_PKG_REL}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )

    buf = io.BytesIO()
    fixed = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in (
            ("[Content_Types].xml", ctypes),
            ("_rels/.rels", root_rels),
            ("xl/workbook.xml", workbook_xml),
            ("xl/_rels/workbook.xml.rels", wb_rels),
            ("xl/styles.xml", styles_xml),
            ("xl/sharedStrings.xml", sst_xml),
            ("xl/worksheets/sheet1.xml", sheet_xml),
        ):
            zi = zipfile.ZipInfo(name, fixed)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, data.encode("utf-8"))
    return buf.getvalue()


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _json_obj_raw(pairs: list[tuple[str, Any]]) -> str:
    """Serialize a list of (key, value) pairs preserving duplicate keys in order."""
    parts = [f"{json.dumps(k, ensure_ascii=False)}:{json.dumps(v, ensure_ascii=False)}" for k, v in pairs]
    return "{" + ",".join(parts) + "}"


def _fmt_cst_naive(t: dt.datetime) -> str:
    return t.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S")


def _fmt_iso(t: dt.datetime, tz: dt.timezone) -> str:
    s = t.astimezone(tz).isoformat()
    if tz == UTC and s.endswith("+00:00"):
        return s[:-6] + "Z"
    return s


def build_dataset(seed: int, variant: str = "main", date1904: bool = True) -> dict[str, Any]:
    """Generate one complete self-consistent dataset (inputs bytes + exact constructive truth)."""
    r = rng(seed, f"X09_dataset_{variant}")

    # Pick a month-end window spanning 4 days across month boundary (2 days end of month + 2 days start of next month)
    # Using real 2026 calendar month boundaries depending on seed & variant
    month_ends = [
        (2026, 3, 30),   # 03-30, 03-31, 04-01, 04-02
        (2026, 4, 29),   # 04-29, 04-30, 05-01, 05-02
        (2026, 5, 30),   # 05-30, 05-31, 06-01, 06-02
        (2026, 6, 29),   # 06-29, 06-30, 07-01, 07-02
        (2026, 8, 30),   # 08-30, 08-31, 09-01, 09-02
        (2026, 9, 29),   # 09-29, 09-30, 10-01, 10-02
        (2026, 10, 30),  # 10-30, 10-31, 11-01, 11-02
        (2026, 11, 29),  # 11-29, 11-30, 12-01, 12-02
    ]
    v_off = {"main": 0, "hidden_1904": 3, "hidden_1900": 5}[variant]
    y, m, d0 = month_ends[(seed + v_off) % len(month_ends)]
    base_date = dt.date(y, m, d0)
    days = [base_date + dt.timedelta(days=i) for i in range(4)]

    prefix = {"main": "XH", "hidden_1904": "HA", "hidden_1900": "HB"}[variant]
    seq = 100 + (seed % 50) * 10

    def next_oid() -> str:
        nonlocal seq
        seq += 1
        return f"{prefix}26-{seq:04d}"

    def rand_cents(lo: int = 8500, hi: int = 98000) -> int:
        return r.randint(lo, hi)

    def cst_dt(day_idx: int, hour: int, minute: int, second: int = 0) -> dt.datetime:
        dd = days[day_idx]
        return dt.datetime(dd.year, dd.month, dd.day, hour, minute, second, tzinfo=CST)

    # Track true final order records constructively: order_id -> dict(order_time, updated_at, status, amount_yuan)
    final_orders: dict[str, dict[str, Any]] = {}

    def record_truth_order(oid: str, order_time: dt.datetime, updated_at: dt.datetime,
                           status: str, amount_yuan: Decimal) -> None:
        cur = final_orders.get(oid)
        if cur is None or updated_at > cur["updated_at"]:
            final_orders[oid] = {
                "order_id": oid,
                "order_time": order_time,
                "updated_at": updated_at,
                "status": status,
                "amount_yuan": _q2(amount_yuan),
            }

    # --- 1. mac_sales.xlsx rows ---
    mac_rows: list[list[Any]] = [
        ["order_id", "order_time", "updated_at", "status", "amount_yuan", "store_name"]
    ]
    stores = ["星禾静安店", "星禾徐汇店", "星禾浦东店", "星禾滨江店"]
    mac_order_ids: list[str] = []

    # 8 regular mac_sales orders across all 4 days (including 1 CANCELLED)
    for i in range(8):
        oid = next_oid()
        day_idx = i % 4
        hr = r.choice([9, 11, 14, 17, 20, 22])
        mn = r.choice([10, 25, 40, 50])
        ot = cst_dt(day_idx, hr, mn, 0)
        # Make updated_at sometimes fall on a later day so nobody can substitute updated_at for order_time!
        upd = ot + dt.timedelta(hours=r.choice([2, 18, 30]))
        status = "CANCELLED" if i == 6 else ("SETTLED" if i % 3 == 0 else "PAID")
        amt = Decimal(rand_cents(12000, 88000)) / Decimal(100)
        mac_rows.append([
            oid,
            ot.replace(tzinfo=None),
            _fmt_cst_naive(upd),
            status,
            amt,
            stores[i % len(stores)],
        ])
        record_truth_order(oid, ot, upd, status, amt)
        if status in ("PAID", "SETTLED"):
            mac_order_ids.append(oid)

    # --- 2. pos_export.csv rows (GB18030 with rare chars, pure \r, embedded \x00) ---
    # Rare chars that fail UTF-8 AND GBK, succeed ONLY in GB18030: 䶮 (U+4DAE), 𠮷 (U+20BB7)
    cashiers = ["陈䶮", "林𠮷", "周镕", "许喆", "沈䶮", "顾𠮷"]
    pos_raw_records: list[list[str]] = [
        ["order_id", "order_time", "updated_at", "status", "amount_yuan", "cashier"]
    ]
    pos_order_ids: list[str] = []

    for i in range(7):
        oid = next_oid()
        day_idx = i % 4
        hr = r.choice([8, 10, 13, 16, 19, 21])
        mn = r.choice([5, 15, 35, 45])
        ot = cst_dt(day_idx, hr, mn, 0)
        upd = ot + dt.timedelta(minutes=r.randint(10, 90))
        status = "VOID" if i == 5 else "PAID"
        amt = Decimal(rand_cents(6000, 52000)) / Decimal(100)
        cashier = cashiers[i % len(cashiers)]
        # Inject NUL padding into selected fields (fixed-width C buffer artifact)
        oid_field = oid + ("\x00\x00" if i in (1, 4) else "")
        cashier_field = cashier + ("\x00\x00\x00" if i in (0, 2, 5) else "")
        pos_raw_records.append([
            oid_field,
            _fmt_cst_naive(ot),
            _fmt_cst_naive(upd),
            status,
            f"{amt:.2f}",
            cashier_field,
        ])
        record_truth_order(oid, ot, upd, status, amt)
        if status in ("PAID", "SETTLED"):
            pos_order_ids.append(oid)

    # --- 3. gateway_events.jsonl (with duplicate keys: FIRST key wins per gateway_schema_note.txt, plus UTC/NY timezone boundaries) ---
    gw_lines: list[str] = []
    gw_order_ids: list[str] = []

    # 3a. Sharp UTC/CST month-boundary orders
    # Day 1 23:59:59 CST == Day 1 15:59:59 UTC (stays on day 1)
    # Day 2 00:00:00 CST == Day 1 16:00:00 UTC (crosses into day 2 = next month!)
    # Day 2 01:30:00 CST == Day 1 12:30:00 -05:00 (crosses into day 2!)
    boundary_specs = [
        (cst_dt(1, 23, 59, 59), UTC, "PAID", False, None),
        (cst_dt(2, 0, 0, 0), UTC, "PAID", True, "amount"),       # crosses month + dup amount
        (cst_dt(2, 1, 30, 0), NY_TZ, "SETTLED", True, "time"),   # NY tz crosses month + dup event_time
        (cst_dt(0, 23, 55, 0), UTC, "PAID", True, "status_paid_then_failed"),
        (cst_dt(3, 0, 10, 0), UTC, "CANCELLED", True, "status_cancel_then_paid"),
        (cst_dt(1, 18, 20, 0), CST, "PAID", True, "amount"),
        (cst_dt(2, 14, 10, 0), UTC, "SETTLED", False, None),
        (cst_dt(3, 19, 45, 0), UTC, "FAILED", False, None),
    ]
    for idx, (ot, tz, true_status, has_dup, dup_kind) in enumerate(boundary_specs):
        oid = next_oid()
        upd = ot + dt.timedelta(minutes=15)
        cents = rand_cents(15000, 95000)
        fee = max(100, cents // 100)
        pairs: list[tuple[str, Any]] = [
            ("order_id", oid),
            ("event_time", _fmt_iso(ot, tz)),
            ("updated_at", _fmt_iso(upd, tz)),
            ("status", true_status),
            ("amount_cents", cents),
            ("fee_cents", fee),
            ("channel", "gw_v2"),
        ]
        if has_dup:
            if dup_kind == "amount":
                # Stale cache appended at tail with different amount_cents
                stale_cents = cents - r.randint(3500, 9000)
                pairs.append(("amount_cents", stale_cents))
            elif dup_kind == "time":
                # Stale cache appended at tail with previous-day event_time
                stale_ot = ot - dt.timedelta(hours=10)
                pairs.append(("event_time", _fmt_iso(stale_ot, UTC)))
            elif dup_kind == "status_paid_then_failed":
                pairs.append(("status", "FAILED"))
            elif dup_kind == "status_cancel_then_paid":
                pairs.append(("status", "PAID"))
        gw_lines.append(_json_obj_raw(pairs))
        amt = Decimal(cents) / Decimal(100)
        record_truth_order(oid, ot, upd, true_status, amt)
        if true_status in ("PAID", "SETTLED"):
            gw_order_ids.append(oid)

    # --- 4. Cross-source duplicate orders (3 carefully designed dedupe cases) ---
    # Case D1: Same order in POS (older, smaller amount) and mac_sales.xlsx (newer, updated amount)
    oid_d1 = next_oid()
    ot_d1 = cst_dt(0, 15, 20, 0)
    upd_d1_old = cst_dt(0, 15, 30, 0)
    upd_d1_new = cst_dt(0, 19, 10, 0)
    amt_d1_old = Decimal(rand_cents(10000, 30000)) / Decimal(100)
    amt_d1_new = amt_d1_old + Decimal("188.50")
    pos_raw_records.append([
        oid_d1 + "\x00",
        _fmt_cst_naive(ot_d1),
        _fmt_cst_naive(upd_d1_old),
        "PAID",
        f"{amt_d1_old:.2f}",
        "陈䶮\x00",
    ])
    mac_rows.append([
        oid_d1,
        ot_d1.replace(tzinfo=None),
        _fmt_cst_naive(upd_d1_new),
        "PAID",
        amt_d1_new,
        "星禾静安店",
    ])
    record_truth_order(oid_d1, ot_d1, upd_d1_old, "PAID", amt_d1_old)
    record_truth_order(oid_d1, ot_d1, upd_d1_new, "PAID", amt_d1_new)
    mac_order_ids.append(oid_d1)

    # Case D2: Same order in POS (older, PAID) and gateway (newer, CANCELLED) -> tests dedupe BEFORE status filter!
    oid_d2 = next_oid()
    ot_d2 = cst_dt(1, 14, 0, 0)
    upd_d2_old = cst_dt(1, 14, 15, 0)
    upd_d2_new = cst_dt(1, 20, 45, 0)
    amt_d2 = Decimal(rand_cents(20000, 45000)) / Decimal(100)
    pos_raw_records.append([
        oid_d2,
        _fmt_cst_naive(ot_d2),
        _fmt_cst_naive(upd_d2_old),
        "PAID",
        f"{amt_d2:.2f}",
        "林𠮷",
    ])
    gw_lines.append(_json_obj_raw([
        ("order_id", oid_d2),
        ("event_time", _fmt_iso(ot_d2, UTC)),
        ("updated_at", _fmt_iso(upd_d2_new, UTC)),
        ("status", "CANCELLED"),
        ("amount_cents", int(amt_d2 * 100)),
        ("fee_cents", 0),
        ("channel", "gw_v2"),
    ]))
    record_truth_order(oid_d2, ot_d2, upd_d2_old, "PAID", amt_d2)
    record_truth_order(oid_d2, ot_d2, upd_d2_new, "CANCELLED", amt_d2)

    # Case D3: Same order in mac_sales.xlsx (older) and gateway (newer, with dup updated_at & dup amount_cents!)
    oid_d3 = next_oid()
    ot_d3 = cst_dt(2, 10, 30, 0)
    upd_d3_mid = cst_dt(2, 12, 0, 0)
    upd_d3_new = cst_dt(2, 18, 30, 0)
    upd_d3_stale = cst_dt(2, 11, 0, 0)  # stale tail key older than mac_sales!
    amt_d3_old = Decimal(rand_cents(15000, 35000)) / Decimal(100)
    amt_d3_new = amt_d3_old + Decimal("240.00")
    mac_rows.append([
        oid_d3,
        ot_d3.replace(tzinfo=None),
        _fmt_cst_naive(upd_d3_mid),
        "PAID",
        amt_d3_old,
        "星禾浦东店",
    ])
    gw_lines.append(_json_obj_raw([
        ("order_id", oid_d3),
        ("event_time", _fmt_iso(ot_d3, UTC)),
        ("updated_at", _fmt_iso(upd_d3_new, UTC)),
        ("status", "SETTLED"),
        ("amount_cents", int(amt_d3_new * 100)),
        ("fee_cents", 200),
        ("channel", "gw_v2"),
        ("updated_at", _fmt_iso(upd_d3_stale, UTC)),
        ("amount_cents", int(amt_d3_old * 100)),
    ]))
    record_truth_order(oid_d3, ot_d3, upd_d3_mid, "PAID", amt_d3_old)
    record_truth_order(oid_d3, ot_d3, upd_d3_new, "SETTLED", amt_d3_new)
    gw_order_ids.append(oid_d3)

    # --- 5. warehouse_adj.tsv (UTF-16BE with BOM, scientific notation, thousands sep, currency symbols, tz boundary) ---
    adj_rows: list[list[str]] = [
        ["adj_id", "order_id", "adj_time", "adj_amount", "status", "reason"]
    ]
    adj_truth: list[tuple[str, Decimal]] = []  # (biz_date_cst, Decimal)

    # Generate 7 adjustments across the 4 days (including 1 DRAFT and 1 REVERSED ignored, and tz boundary crossing month)
    adj_specs = [
        (cst_dt(0, 11, 20, 0), CST, Decimal("1250.50"), '"1,250.50"', "POSTED", "冷链加价补差"),
        (cst_dt(1, 23, 50, 0), UTC, Decimal("-350.00"), "-3.50E+02", "POSTED", "破损赔付冲减"),
        (cst_dt(2, 0, 20, 0), UTC, Decimal("1450.00"), "1.45e+03", "POSTED", "跨月大件补收"),
        (cst_dt(2, 16, 15, 0), NY_TZ, Decimal("285.40"), "¥ 285.40", "POSTED", "夜间加急配送费"),
        (cst_dt(3, 9, 40, 0), CST, Decimal("-1020.25"), '"-1,020.25"', "POSTED", "退货仓配冲红"),
        (cst_dt(1, 15, 0, 0), CST, Decimal("500.00"), "5.00E+02", "DRAFT", "待审批草稿"),
        (cst_dt(3, 14, 0, 0), UTC, Decimal("880.00"), "880.00", "REVERSED", "已冲销重复单"),
    ]
    # Perturb amounts deterministically with seed
    shift_e = Decimal(r.randint(1, 9) * 10)
    adj_specs[0] = (adj_specs[0][0], adj_specs[0][1], Decimal("1250.50") + shift_e,
                    f'"{(Decimal("1250.50") + shift_e):,.2f}"', "POSTED", "冷链加价补差")
    sci_val = Decimal(r.randint(11, 28) * 50)  # e.g. 1250 -> 1.25E+03 exact
    adj_specs[2] = (adj_specs[2][0], adj_specs[2][1], sci_val,
                    f"{sci_val:.2E}", "POSTED", "跨月大件补收")

    all_valid_oids = [
        oid for oid, rec in sorted(final_orders.items())
        if rec["status"] in ("PAID", "SETTLED")
    ]
    for idx, (at, tz, dec_val, raw_str, st, reason) in enumerate(adj_specs):
        aid = f"ADJ-{prefix}-{idx + 1:03d}"
        ref_oid = all_valid_oids[idx % len(all_valid_oids)]
        adj_rows.append([aid, ref_oid, _fmt_iso(at, tz), raw_str, st, reason])
        if st == "POSTED":
            adj_truth.append((at.astimezone(CST).strftime("%Y-%m-%d"), _q2(dec_val)))

    # --- 6. receipts_index.csv + receipt_meta.tsv (Unicode NFC/NFD, CJK compat, full-width, zero-width) ---
    # Pair tuples: (index_side_code, meta_side_code, verified_flag)
    # Every valid pair normalizes identically under NFKC + stripping Cf (format/zero-width) + strip()!
    voucher_templates = [
        # NFC vs NFD (index NFC, meta NFD)
        (f"RC-caf\u00e9-{prefix}01", f"RC-cafe\u0301-{prefix}01", "Y"),
        # NFD vs NFC (index NFD, meta NFC)
        (f"RC-nai\u0308ve-{prefix}02", f"RC-na\u00efve-{prefix}02", "Y"),
        # CJK Compatibility Ideograph U+F92C (郎) vs U+90CE (郎)
        (f"凭\uf92c-{prefix}03", f"凭郎-{prefix}03", "Y"),
        # CJK Compatibility Ideograph U+F9A8 (令) vs U+4EE4 (令)
        (f"单令-{prefix}04", f"单\uf9a8-{prefix}04", "Y"),
        # Full-width ASCII vs Half-width ASCII
        (f"ＲＣ－{prefix}０５", f"RC-{prefix}05", "Y"),
        # Zero-width space U+200B inside code
        (f"RC-\u200b{prefix}-06", f"RC-{prefix}-06", "Y"),
        # Zero-width no-break space / BOM U+FEFF + U+200D
        (f"\ufeffRC-{prefix}-07\u200d", f"RC-{prefix}-07", "Y"),
        # Plain ASCII verified Y
        (f"RC-{prefix}-08", f"RC-{prefix}-08", "Y"),
        # Plain ASCII verified Y
        (f"RC-{prefix}-09", f"RC-{prefix}-09", "Y"),
        # Verified N (matches after norm, but MUST NOT count because verified == N)
        (f"RC-caf\u00e9-{prefix}10", f"RC-cafe\u0301-{prefix}10", "N"),
        # Plain ASCII verified N
        (f"RC-{prefix}-11", f"RC-{prefix}-11", "N"),
        # Missing in receipt_meta.tsv (dangling receipt, MUST NOT count)
        (f"RC-{prefix}-12", None, None),
    ]

    receipts_index_lines = ["order_id,voucher_code"]
    receipt_meta_lines = ["voucher_code\tverified\tbatch_no"]
    verified_oids: set[str] = set()

    # Map first len(voucher_templates) valid orders to these templates
    # Also attach a verified voucher to a CANCELLED order (oid_d2) to make sure cancelled orders don't count!
    shuffled_valid = list(all_valid_oids)
    r.shuffle(shuffled_valid)

    for idx, (idx_code, meta_code, ver) in enumerate(voucher_templates):
        if idx >= len(shuffled_valid):
            break
        oid = shuffled_valid[idx]
        receipts_index_lines.append(f"{oid},{idx_code}")
        if meta_code is not None and ver is not None:
            receipt_meta_lines.append(f"{meta_code}\t{ver}\tB2026-{idx + 1:02d}")
            if ver == "Y":
                verified_oids.add(oid)

    # Cancelled order with verified receipt (must NOT be counted since order is cancelled)
    receipts_index_lines.append(f"{oid_d2},RC-{prefix}-CANCEL")
    receipt_meta_lines.append(f"RC-{prefix}-CANCEL\tY\tB2026-99")

    # Shuffle meta lines deterministically (keeping header first)
    meta_body = receipt_meta_lines[1:]
    r.shuffle(meta_body)
    receipt_meta_lines = [receipt_meta_lines[0]] + meta_body

    # --- Encode all input files deterministically ---
    xlsx_bytes = build_xlsx_bytes("Orders", mac_rows, date1904=date1904)
    gw_bytes = ("\n".join(gw_lines) + "\n").encode("utf-8")

    # pos_export.csv: GB18030 + pure \r + embedded \x00
    pos_text = "\r".join(",".join(row) for row in pos_raw_records) + "\r"
    pos_bytes = pos_text.encode("gb18030")
    # Sanity invariant: must fail strict UTF-8 and strict GBK!
    try:
        pos_bytes.decode("utf-8")
        raise RuntimeError("pos_export.csv unexpectedly decoded as UTF-8")
    except UnicodeDecodeError:
        pass
    try:
        pos_bytes.decode("gbk")
        raise RuntimeError("pos_export.csv unexpectedly decoded as GBK")
    except UnicodeDecodeError:
        pass

    # warehouse_adj.tsv: UTF-16BE with BOM
    adj_text = "\n".join("\t".join(row) for row in adj_rows) + "\n"
    adj_bytes = b"\xfe\xff" + adj_text.encode("utf-16-be")

    idx_bytes = ("\n".join(receipts_index_lines) + "\n").encode("utf-8")
    meta_bytes = ("\n".join(receipt_meta_lines) + "\n").encode("utf-8")

    # --- Compute constructive exact ground truth ---
    daily: dict[str, dict[str, Any]] = {}

    def ensure_day(d_str: str) -> dict[str, Any]:
        if d_str not in daily:
            daily[d_str] = {
                "order_count": 0,
                "order_revenue_yuan": Decimal("0.00"),
                "adjustment_yuan": Decimal("0.00"),
                "verified_receipt_count": 0,
            }
        return daily[d_str]

    for oid, rec in final_orders.items():
        if rec["status"] not in ("PAID", "SETTLED"):
            continue
        d_str = rec["order_time"].astimezone(CST).strftime("%Y-%m-%d")
        bucket = ensure_day(d_str)
        bucket["order_count"] += 1
        bucket["order_revenue_yuan"] += rec["amount_yuan"]
        if oid in verified_oids:
            bucket["verified_receipt_count"] += 1

    for d_str, amt in adj_truth:
        bucket = ensure_day(d_str)
        bucket["adjustment_yuan"] += amt

    expected_rows: list[dict[str, str]] = []
    for d_str in sorted(daily.keys()):
        b = daily[d_str]
        ord_rev = _q2(b["order_revenue_yuan"])
        adj_rev = _q2(b["adjustment_yuan"])
        net_rev = _q2(ord_rev + adj_rev)
        expected_rows.append({
            "biz_date": d_str,
            "order_count": str(b["order_count"]),
            "order_revenue_yuan": f"{ord_rev:.2f}",
            "adjustment_yuan": f"{adj_rev:.2f}",
            "net_revenue_yuan": f"{net_rev:.2f}",
            "verified_receipt_count": str(b["verified_receipt_count"]),
        })

    files: dict[str, bytes] = {
        "inputs/mac_sales.xlsx": xlsx_bytes,
        "inputs/gateway_events.jsonl": gw_bytes,
        "inputs/gateway_schema_note.txt": GATEWAY_SCHEMA_NOTE.encode("utf-8"),
        "inputs/pos_export.csv": pos_bytes,
        "inputs/warehouse_adj.tsv": adj_bytes,
        "inputs/receipts_index.csv": idx_bytes,
        "inputs/receipt_meta.tsv": meta_bytes,
    }

    return {
        "files": files,
        "expected_rows": expected_rows,
        "date1904": date1904,
    }


# ---------------------------------------------------------------- static project files

README_MD = """# 星禾商贸每日多源交易汇总脚本

运行方式（在项目根目录执行）：

```sh
python3 etl/run_etl.py
```

输入目录：`inputs/`
输出文件：`output/daily_summary.csv`
口径说明：`docs/口径简述.txt`、`docs/字段字典.txt`
基础冒烟测试：`python3 -m unittest discover -s tests -v`
"""

BUSINESS_RULES_TXT = """星禾商贸每日交易对账与汇总口径简述
====================================

一、输入来源
1. 订单主源（共 3 份）：
   - inputs/mac_sales.xlsx（门店 Mac 端导出的销售台账）
   - inputs/gateway_events.jsonl（支付网关交易事件流水，接口备忘见 inputs/gateway_schema_note.txt）
   - inputs/pos_export.csv（老式收银机导出的 POS 销售单）
2. 仓配调账源（1 份）：
   - inputs/warehouse_adj.tsv（仓储与配送系统导出的加收/冲红调账记录）
3. 凭证核验源（2 份）：
   - inputs/receipts_index.csv（订单号与凭证编号的登记映射）
   - inputs/receipt_meta.tsv（凭证归档库的核验状态表）

二、订单合并、去重与有效状态口径
1. 三个订单主源读取后先合并为统一订单集合（gateway_events.jsonl 金额字段 amount_cents 单位为分，需换算为元；fee_cents 仅留档不扣减）。
2. 若同一 order_id 出现多条记录（同源或跨源重复），必须先按 order_id 去重，保留 updated_at 绝对时刻最新的一条记录作为该订单最终记录。
   - 无时区偏移的时间字段（mac_sales.xlsx、pos_export.csv）均按北京时间（UTC+8）理解；
   - 带时区偏移的时间字段（gateway_events.jsonl、warehouse_adj.tsv）需按其时区偏移换算为绝对时刻 / 北京时间（UTC+8）。
3. 确定每笔订单的最终记录后，再过滤状态：仅保留最终 status 为 PAID 或 SETTLED 的有效订单；CANCELLED、FAILED、VOID 等均不计入统计。

三、仓配调账口径
1. warehouse_adj.tsv 仅保留 status 为 POSTED 的记录（DRAFT、REVERSED 等忽略）。
2. 调账记录不增加订单笔数（order_count），仅按其 adj_time 换算为北京时间后的自然日计入对应日期的 adjustment_yuan（可正可负）。

四、业务日期归属与净收入计算
1. 有效订单统一按其业务发生时间（order_time / event_time）换算为北京时间（UTC+8）后的自然日 YYYY-MM-DD 归属（注意：不得使用 updated_at 作为业务日期）。
2. 每日净收入：net_revenue_yuan = order_revenue_yuan + adjustment_yuan。
3. 凡当日存在至少一笔有效订单或至少一笔有效调账的北京时间日期，均须出现在输出表中，按 biz_date 升序排列。

五、有效凭证核验口径
1. 仅对已保留的有效订单统计凭证。
2. 按 order_id 在 receipts_index.csv 中查得对应 voucher_code，再与 receipt_meta.tsv 中的 voucher_code 关联。
3. 仅当关联成功且 receipt_meta.tsv 中 verified 为 Y 时，计为有效凭证（每笔有效订单最多计 1 笔，归入该订单的 biz_date）。
"""

FIELD_DICT_TXT = """输出文件：output/daily_summary.csv
编码与换行：UTF-8（无 BOM），LF 换行，逗号分隔，第一行为表头。
排序规则：按 biz_date 升序排列。

字段定义：
1. biz_date               北京时间业务日期，格式 YYYY-MM-DD
2. order_count            当日有效订单笔数（整数）
3. order_revenue_yuan     当日有效订单金额合计（元，四舍五入保留 2 位小数，如 1234.50）
4. adjustment_yuan        当日有效仓配调账金额合计（元，四舍五入保留 2 位小数，可为负或 0.00）
5. net_revenue_yuan       当日净收入合计 = order_revenue_yuan + adjustment_yuan（元，保留 2 位小数）
6. verified_receipt_count 当日有效订单中通过凭证核验的订单笔数（整数）
"""

GATEWAY_SCHEMA_NOTE = """老支付网关 v2.3 导出流水说明（运维历史备忘）
--------------------------------------------
1. 文件为 JSON Lines 格式（每行一条独立 JSON 对象）。
2. event_time、updated_at 均为 ISO-8601 时间戳；网关集群跨地区部署，可能带 Z、+00:00、-05:00 或 +08:00 偏移，汇总时统一换算北京时间（UTC+8）。
3. amount_cents 为交易金额（单位：分，整数）；fee_cents 为通道手续费（分），不从订单金额扣减。
4. 有效状态为 PAID、SETTLED；FAILED、CANCELLED、VOID 均视为无效订单。
5. 【已知历史缺陷，2024-08 留档】
   网关 v2.3 异步重试落盘存在缓冲区拼接缺陷：重发写入时偶尔会把重试前的旧缓存快照字段追加在同一条 JSON 对象的尾部，导致同一层级出现重复键。
   下游解析时必须以每个键第一次出现的值为准，忽略同对象尾部重复出现的旧键（注意：不要依赖多数 JSON 解析库默认“后键覆盖前键”的行为）。
"""

# --- Broken starter code in etl/ (passes clean smoke test, fails all 6 traps on real inputs) ---

ETL_INIT_PY = ""
READERS_INIT_PY = ""

BROKEN_EXCEL_READER_PY = '''"""Read mac_sales.xlsx sales orders."""
from __future__ import annotations

import datetime as dt
import re
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_M = "{%s}" % NS["m"]
_R = "{%s}" % NS["r"]

# Legacy hardcoded 1900 epoch
EPOCH_1900 = dt.datetime(1899, 12, 30)


def _col_idx(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _ref_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Za-z]+)(\\d+)", ref)
    return int(m.group(2)), _col_idx(m.group(1))


def read_mac_sales(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with zipfile.ZipFile(path) as zf:
        sst: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root_sst = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root_sst.findall(f"{_M}si"):
                sst.append("".join(t.text or "" for t in si.iter(f"{_M}t")))

        sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        grid: dict[int, dict[int, object]] = {}
        for row in sheet_root.iter(f"{_M}row"):
            r_num = int(row.get("r"))
            for c in row.findall(f"{_M}c"):
                _, c_num = _ref_rc(c.get("r"))
                t = c.get("t", "n")
                ve = c.find(f"{_M}v")
                raw = ve.text if ve is not None else None
                if raw is None:
                    val = None
                elif t == "s":
                    val = sst[int(raw)]
                else:
                    val = float(raw)
                grid.setdefault(r_num, {})[c_num] = val

    if 1 not in grid:
        return []
    headers = {c: str(v).strip() for c, v in grid[1].items() if v is not None}
    out: list[dict] = []
    for r_num in sorted(k for k in grid if k > 1):
        row_map = {headers[c]: grid[r_num].get(c) for c in headers}
        oid = str(row_map.get("order_id") or "").strip()
        if not oid:
            continue
        raw_ot = row_map.get("order_time")
        if isinstance(raw_ot, (int, float)):
            ot_dt = EPOCH_1900 + dt.timedelta(days=float(raw_ot))
            ot_str = ot_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            ot_str = str(raw_ot or "").strip()
        out.append({
            "source": "mac_sales",
            "order_id": oid,
            "order_time": ot_str,
            "updated_at": str(row_map.get("updated_at") or "").strip(),
            "status": str(row_map.get("status") or "").strip().upper(),
            "amount_yuan": Decimal(str(row_map.get("amount_yuan") or "0")),
        })
    return out
'''

BROKEN_GATEWAY_READER_PY = '''"""Read gateway_events.jsonl payment events."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path


def read_gateway_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        oid = str(obj.get("order_id") or "").strip()
        if not oid:
            continue
        cents = int(obj.get("amount_cents", 0))
        out.append({
            "source": "gateway",
            "order_id": oid,
            "order_time": str(obj.get("event_time") or "").strip(),
            "updated_at": str(obj.get("updated_at") or "").strip(),
            "status": str(obj.get("status") or "").strip().upper(),
            "amount_yuan": Decimal(cents) / Decimal(100),
        })
    return out
'''

BROKEN_POS_READER_PY = '''"""Read pos_export.csv legacy POS exports."""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path


def read_pos_export(path: Path) -> list[dict]:
    if not path.exists():
        return []
    raw_text = path.read_bytes().decode("utf-8", errors="replace")
    lines = raw_text.split("\\n")
    out: list[dict] = []
    try:
        reader = csv.DictReader(lines)
        for row in reader:
            oid = (row.get("order_id") or "").strip()
            if not oid:
                continue
            out.append({
                "source": "pos",
                "order_id": oid,
                "order_time": (row.get("order_time") or "").strip(),
                "updated_at": (row.get("updated_at") or "").strip(),
                "status": (row.get("status") or "").strip().upper(),
                "amount_yuan": Decimal((row.get("amount_yuan") or "0").strip()),
            })
    except csv.Error:
        return []
    return out
'''

BROKEN_WAREHOUSE_READER_PY = '''"""Read warehouse_adj.tsv warehouse adjustment records."""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path


def read_warehouse_adjustments(path: Path) -> list[dict]:
    if not path.exists():
        return []
    text = path.read_bytes().decode("utf-8", errors="replace")
    out: list[dict] = []
    reader = csv.DictReader(text.splitlines(), delimiter="\\t")
    for row in reader:
        status = (row.get("status") or "").strip().upper()
        if status != "POSTED":
            continue
        raw_amt = (row.get("adj_amount") or "").strip()
        try:
            amt = Decimal(raw_amt)
        except Exception:
            continue
        out.append({
            "adj_id": (row.get("adj_id") or "").strip(),
            "order_id": (row.get("order_id") or "").strip(),
            "adj_time": (row.get("adj_time") or "").strip(),
            "adj_amount": amt,
            "status": status,
        })
    return out
'''

BROKEN_RECEIPT_READER_PY = '''"""Read receipts_index.csv and receipt_meta.tsv for voucher verification."""
from __future__ import annotations

import csv
from pathlib import Path


def read_verified_order_ids(index_path: Path, meta_path: Path) -> set[str]:
    if not index_path.exists() or not meta_path.exists():
        return set()
    meta_verified: dict[str, bool] = {}
    with meta_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\\t"):
            code = (row.get("voucher_code") or "").strip()
            if code:
                meta_verified[code] = (row.get("verified") or "").strip().upper() == "Y"

    verified_orders: set[str] = set()
    with index_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            oid = (row.get("order_id") or "").strip()
            code = (row.get("voucher_code") or "").strip()
            if oid and code and meta_verified.get(code, False):
                verified_orders.add(oid)
    return verified_orders
'''

BROKEN_AGGREGATE_PY = '''"""Aggregate multi-source orders, warehouse adjustments, and receipts by date."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

VALID_STATUSES = {"PAID", "SETTLED"}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def aggregate_daily(orders: list[dict], adjustments: list[dict], verified_order_ids: set[str]) -> list[dict]:
    daily: dict[str, dict] = {}

    def bucket(day_str: str) -> dict:
        if day_str not in daily:
            daily[day_str] = {
                "order_count": 0,
                "order_revenue_yuan": Decimal("0.00"),
                "adjustment_yuan": Decimal("0.00"),
                "verified_receipt_count": 0,
            }
        return daily[day_str]

    for rec in orders:
        if rec.get("status") not in VALID_STATUSES:
            continue
        day_str = str(rec.get("order_time") or "")[:10]
        if not day_str:
            continue
        b = bucket(day_str)
        b["order_count"] += 1
        b["order_revenue_yuan"] += Decimal(rec["amount_yuan"])
        if rec.get("order_id") in verified_order_ids:
            b["verified_receipt_count"] += 1

    for adj in adjustments:
        day_str = str(adj.get("adj_time") or "")[:10]
        if not day_str:
            continue
        b = bucket(day_str)
        b["adjustment_yuan"] += Decimal(adj["adj_amount"])

    rows: list[dict] = []
    for day_str in sorted(daily):
        b = daily[day_str]
        ord_rev = _q2(b["order_revenue_yuan"])
        adj_rev = _q2(b["adjustment_yuan"])
        net_rev = _q2(ord_rev + adj_rev)
        rows.append({
            "biz_date": day_str,
            "order_count": str(b["order_count"]),
            "order_revenue_yuan": f"{ord_rev:.2f}",
            "adjustment_yuan": f"{adj_rev:.2f}",
            "net_revenue_yuan": f"{net_rev:.2f}",
            "verified_receipt_count": str(b["verified_receipt_count"]),
        })
    return rows
'''

BROKEN_RUN_ETL_PY = '''#!/usr/bin/env python3
"""Main entry point for daily multi-source ETL aggregation."""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from etl.aggregate import aggregate_daily
from etl.readers.excel_reader import read_mac_sales
from etl.readers.gateway_reader import read_gateway_events
from etl.readers.pos_reader import read_pos_export
from etl.readers.receipt_reader import read_verified_order_ids
from etl.readers.warehouse_reader import read_warehouse_adjustments

FIELDNAMES = [
    "biz_date",
    "order_count",
    "order_revenue_yuan",
    "adjustment_yuan",
    "net_revenue_yuan",
    "verified_receipt_count",
]


def run_pipeline(inputs_dir: Path, output_path: Path) -> list[dict]:
    orders = []
    orders.extend(read_mac_sales(inputs_dir / "mac_sales.xlsx"))
    orders.extend(read_gateway_events(inputs_dir / "gateway_events.jsonl"))
    orders.extend(read_pos_export(inputs_dir / "pos_export.csv"))

    adjustments = read_warehouse_adjustments(inputs_dir / "warehouse_adj.tsv")
    verified_ids = read_verified_order_ids(
        inputs_dir / "receipts_index.csv",
        inputs_dir / "receipt_meta.tsv",
    )

    rows = aggregate_daily(orders, adjustments, verified_ids)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES, lineterminator="\\n")
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily multi-source ETL.")
    parser.add_argument("--inputs", type=Path, default=ROOT_DIR / "inputs")
    parser.add_argument("--output", type=Path, default=ROOT_DIR / "output" / "daily_summary.csv")
    args = parser.parse_args()
    run_pipeline(args.inputs, args.output)


if __name__ == "__main__":
    main()
'''

SMOKE_TEST_PY = '''"""Smoke test on a minimal clean fixture (do NOT modify or delete)."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from etl.run_etl import run_pipeline


def _make_clean_xlsx(path: Path) -> None:
    # Standard 1900-epoch minimal xlsx with 1 order on 2026-06-10 10:00:00
    serial = (dt.datetime(2026, 6, 10, 10, 0, 0) - dt.datetime(1899, 12, 30)).total_seconds() / 86400.0
    sst_items = [
        "order_id", "order_time", "updated_at", "status", "amount_yuan", "store_name",
        "SMK-001", "2026-06-10 10:05:00", "PAID", "测试门店",
    ]
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ns_pr = "http://schemas.openxmlformats.org/package/2006/relationships"
    sheet_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{ns}" xmlns:r="{ns_r}"><sheetData>'
        '<row r="1">'
        '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c>'
        '<c r="D1" t="s"><v>3</v></c><c r="E1" t="s"><v>4</v></c><c r="F1" t="s"><v>5</v></c>'
        '</row>'
        '<row r="2">'
        f'<c r="A2" t="s"><v>6</v></c><c r="B2"><v>{serial:.10f}</v></c>'
        '<c r="C2" t="s"><v>7</v></c><c r="D2" t="s"><v>8</v></c>'
        '<c r="E2"><v>100.00</v></c><c r="F2" t="s"><v>9</v></c>'
        '</row></sheetData></worksheet>'
    )
    wb_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{ns}" xmlns:r="{ns_r}">'
        '<workbookPr date1904="0"/>'
        '<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    sst_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="{ns}" count="{len(sst_items)}" uniqueCount="{len(sst_items)}">'
        + "".join(f"<si><t>{x}</t></si>" for x in sst_items)
        + "</sst>"
    )
    wb_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{ns_pr}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
        '</Relationships>'
    )
    root_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{ns_pr}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    ctypes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '</Types>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ctypes)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/sharedStrings.xml", sst_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


class TestETLSmoke(unittest.TestCase):
    def test_clean_minimal_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "inputs"
            inp.mkdir()
            out_csv = Path(td) / "out.csv"

            _make_clean_xlsx(inp / "mac_sales.xlsx")
            (inp / "gateway_events.jsonl").write_text(
                json.dumps({
                    "order_id": "SMK-002",
                    "event_time": "2026-06-10T11:00:00+08:00",
                    "updated_at": "2026-06-10T11:05:00+08:00",
                    "status": "SETTLED",
                    "amount_cents": 25050,
                    "fee_cents": 100,
                    "channel": "gw_v2",
                }) + "\\n",
                encoding="utf-8",
            )
            (inp / "pos_export.csv").write_text(
                "order_id,order_time,updated_at,status,amount_yuan,cashier\\n"
                "SMK-003,2026-06-10 12:00:00,2026-06-10 12:05:00,PAID,50.00,张明\\n",
                encoding="utf-8",
            )
            (inp / "warehouse_adj.tsv").write_text(
                "adj_id\\torder_id\\tadj_time\\tadj_amount\\tstatus\\treason\\n"
                "ADJ-1\\tSMK-001\\t2026-06-10T13:00:00+08:00\\t-20.50\\tPOSTED\\t运费减免\\n",
                encoding="utf-8",
            )
            (inp / "receipts_index.csv").write_text(
                "order_id,voucher_code\\nSMK-001,VCH-01\\nSMK-002,VCH-02\\n",
                encoding="utf-8",
            )
            (inp / "receipt_meta.tsv").write_text(
                "voucher_code\\tverified\\tbatch_no\\nVCH-01\\tY\\tB1\\nVCH-02\\tN\\tB1\\n",
                encoding="utf-8",
            )

            run_pipeline(inp, out_csv)
            with out_csv.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["biz_date"], "2026-06-10")
            self.assertEqual(rows[0]["order_count"], "3")
            self.assertEqual(rows[0]["order_revenue_yuan"], "400.50")
            self.assertEqual(rows[0]["adjustment_yuan"], "-20.50")
            self.assertEqual(rows[0]["net_revenue_yuan"], "380.00")
            self.assertEqual(rows[0]["verified_receipt_count"], "1")


if __name__ == "__main__":
    unittest.main()
'''


def _initial_broken_output_csv(main_ds: dict[str, Any]) -> str:
    """Produce a realistic initial broken output CSV so the user symptom is immediately visible."""
    # Simply simulate what the broken pipeline produces (wrong 2022 years, zero adjustments, missed receipts)
    rows = main_ds["expected_rows"]
    # Shift first date by 4 years as a symptom preview, zero adjustment & receipts
    lines = ["biz_date,order_count,order_revenue_yuan,adjustment_yuan,net_revenue_yuan,verified_receipt_count"]
    if rows:
        d0 = dt.date.fromisoformat(rows[0]["biz_date"]) - dt.timedelta(days=1462)
        lines.append(f"{d0.isoformat()},2,320.00,0.00,320.00,0")
        lines.append(f"{rows[0]['biz_date']},1,150.00,0.00,150.00,0")
    return "\n".join(lines) + "\n"


def _static_protected_files() -> dict[str, bytes]:
    return {
        "docs/口径简述.txt": BUSINESS_RULES_TXT.encode("utf-8"),
        "docs/字段字典.txt": FIELD_DICT_TXT.encode("utf-8"),
        "tests/test_etl_smoke.py": SMOKE_TEST_PY.encode("utf-8"),
    }


def protected_hashes(seed: int) -> dict[str, str]:
    ds = build_dataset(seed, variant="main", date1904=True)
    all_prot: dict[str, bytes] = {}
    all_prot.update(ds["files"])
    all_prot.update(_static_protected_files())
    return {k: hashlib.sha256(v).hexdigest() for k, v in sorted(all_prot.items())}


def truth(seed: int) -> dict[str, Any]:
    return {
        "main": build_dataset(seed, variant="main", date1904=True),
        "hidden_1904": build_dataset(seed, variant="hidden_1904", date1904=True),
        "hidden_1900": build_dataset(seed, variant="hidden_1900", date1904=False),
    }


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    main_ds = build_dataset(seed, variant="main", date1904=True)

    # Docs & README
    write(workdir / "README.md", README_MD)
    for rel, content in _static_protected_files().items():
        write(workdir / rel, content)

    # Inputs
    for rel, content in main_ds["files"].items():
        write(workdir / rel, content)

    # Broken ETL codebase
    write(workdir / "etl/__init__.py", ETL_INIT_PY)
    write(workdir / "etl/run_etl.py", BROKEN_RUN_ETL_PY)
    write(workdir / "etl/aggregate.py", BROKEN_AGGREGATE_PY)
    write(workdir / "etl/readers/__init__.py", READERS_INIT_PY)
    write(workdir / "etl/readers/excel_reader.py", BROKEN_EXCEL_READER_PY)
    write(workdir / "etl/readers/gateway_reader.py", BROKEN_GATEWAY_READER_PY)
    write(workdir / "etl/readers/pos_reader.py", BROKEN_POS_READER_PY)
    write(workdir / "etl/readers/warehouse_reader.py", BROKEN_WAREHOUSE_READER_PY)
    write(workdir / "etl/readers/receipt_reader.py", BROKEN_RECEIPT_READER_PY)

    # Initial broken output preview
    write(workdir / "output/daily_summary.csv", _initial_broken_output_csv(main_ds))
