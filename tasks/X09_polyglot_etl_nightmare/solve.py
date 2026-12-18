"""Independent reference solution for X09_polyglot_etl_nightmare (never imports gen.py)."""
from __future__ import annotations

from pathlib import Path

from lib.common import python_exe, run

FIXED_EXCEL_READER = '''"""Read mac_sales.xlsx sales orders with proper 1900/1904 epoch detection."""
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
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_M = "{%s}" % NS["m"]
_R = "{%s}" % NS["r"]

EPOCH_1900 = dt.datetime(1899, 12, 30)
EPOCH_1904 = dt.datetime(1904, 1, 1)


def _col_idx(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _ref_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Za-z]+)(\\d+)", ref.strip())
    return int(m.group(2)), _col_idx(m.group(1))


def _is_date1904(zf: zipfile.ZipFile) -> bool:
    if "xl/workbook.xml" not in zf.namelist():
        return False
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    pr = wb.find(f"{_M}workbookPr")
    if pr is None:
        return False
    val = (pr.get("date1904") or "").strip().lower()
    return val in ("1", "true")


def _first_sheet_path(zf: zipfile.ZipFile) -> str:
    names = set(zf.namelist())
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rels = {}
        for rel in rels_root:
            tgt = rel.get("Target", "")
            tgt = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
            rels[rel.get("Id")] = tgt
        sheets_el = wb.find(f"{_M}sheets")
        if sheets_el is not None:
            for sh in sheets_el:
                rid = sh.get(f"{_R}id")
                if rid in rels and rels[rid] in names:
                    return rels[rid]
    return "xl/worksheets/sheet1.xml"


def read_mac_sales(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with zipfile.ZipFile(path) as zf:
        use_1904 = _is_date1904(zf)
        epoch = EPOCH_1904 if use_1904 else EPOCH_1900

        sst: list[str] = []
        sst_name = next((n for n in zf.namelist() if n.lower() == "xl/sharedstrings.xml"), None)
        if sst_name:
            root_sst = ET.fromstring(zf.read(sst_name))
            for si in root_sst.findall(f"{_M}si"):
                sst.append("".join(t.text or "" for t in si.iter(f"{_M}t")))

        sheet_root = ET.fromstring(zf.read(_first_sheet_path(zf)))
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
                elif t == "inlineStr":
                    ise = c.find(f"{_M}is")
                    val = "".join(x.text or "" for x in ise.iter(f"{_M}t")) if ise is not None else ""
                elif t == "str":
                    val = raw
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
            ot_dt = epoch + dt.timedelta(days=float(raw_ot))
            ot_str = ot_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            ot_str = str(raw_ot or "").strip()
        raw_upd = row_map.get("updated_at")
        if isinstance(raw_upd, (int, float)):
            upd_str = (epoch + dt.timedelta(days=float(raw_upd))).strftime("%Y-%m-%d %H:%M:%S")
        else:
            upd_str = str(raw_upd or "").strip()
        out.append({
            "source": "mac_sales",
            "order_id": oid,
            "order_time": ot_str,
            "updated_at": upd_str,
            "status": str(row_map.get("status") or "").strip().upper(),
            "amount_yuan": Decimal(str(row_map.get("amount_yuan") or "0").strip()),
        })
    return out
'''

FIXED_GATEWAY_READER = '''"""Read gateway_events.jsonl preserving FIRST key on duplicate JSON keys."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path


def _first_key_wins(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k not in out:
            out[k] = v
    return out


def read_gateway_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line, object_pairs_hook=_first_key_wins)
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

FIXED_POS_READER = '''"""Read pos_export.csv handling GB18030, Classic Mac CR, and embedded NUL bytes."""
from __future__ import annotations

import csv
import io
from decimal import Decimal
from pathlib import Path


def _decode_pos_bytes(raw: bytes) -> str:
    if raw.startswith(b"\\xef\\xbb\\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030")


def read_pos_export(path: Path) -> list[dict]:
    if not path.exists():
        return []
    text = _decode_pos_bytes(path.read_bytes())
    text = text.replace("\\x00", "").replace("\\r\\n", "\\n").replace("\\r", "\\n")
    out: list[dict] = []
    reader = csv.DictReader(io.StringIO(text, newline=""))
    for row in reader:
        cleaned = {
            (k or "").strip(): (v or "").replace("\\x00", "").strip()
            for k, v in row.items()
            if k is not None
        }
        oid = cleaned.get("order_id", "")
        if not oid:
            continue
        out.append({
            "source": "pos",
            "order_id": oid,
            "order_time": cleaned.get("order_time", ""),
            "updated_at": cleaned.get("updated_at", ""),
            "status": cleaned.get("status", "").upper(),
            "amount_yuan": Decimal(cleaned.get("amount_yuan", "0").replace(",", "")),
        })
    return out
'''

FIXED_WAREHOUSE_READER = '''"""Read warehouse_adj.tsv handling UTF-16BE BOM, thousands separators, and scientific notation."""
from __future__ import annotations

import csv
import io
from decimal import Decimal
from pathlib import Path


def _decode_tsv(raw: bytes) -> str:
    if raw.startswith((b"\\xfe\\xff", b"\\xff\\xfe")):
        return raw.decode("utf-16")
    if raw.startswith(b"\\xef\\xbb\\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030")


def _parse_amount(raw: str) -> Decimal:
    s = raw.strip().strip('"').strip("'")
    for sym in ("¥", "￥", "$", ","):
        s = s.replace(sym, "")
    s = "".join(s.split())
    return Decimal(s)


def read_warehouse_adjustments(path: Path) -> list[dict]:
    if not path.exists():
        return []
    text = _decode_tsv(path.read_bytes()).replace("\\r\\n", "\\n").replace("\\r", "\\n")
    out: list[dict] = []
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter="\\t")
    for row in reader:
        status = (row.get("status") or "").strip().upper()
        if status != "POSTED":
            continue
        raw_amt = (row.get("adj_amount") or "").strip()
        if not raw_amt:
            continue
        amt = _parse_amount(raw_amt)
        out.append({
            "adj_id": (row.get("adj_id") or "").strip(),
            "order_id": (row.get("order_id") or "").strip(),
            "adj_time": (row.get("adj_time") or "").strip(),
            "adj_amount": amt,
            "status": status,
        })
    return out
'''

FIXED_RECEIPT_READER = '''"""Read receipts_index.csv and receipt_meta.tsv with Unicode NFKC + format-char normalization."""
from __future__ import annotations

import csv
import unicodedata
from pathlib import Path


def _norm_code(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Cf")
    return s.strip()


def read_verified_order_ids(index_path: Path, meta_path: Path) -> set[str]:
    if not index_path.exists() or not meta_path.exists():
        return set()
    meta_verified: dict[str, bool] = {}
    with meta_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter="\\t"):
            code = _norm_code(row.get("voucher_code") or "")
            if code:
                meta_verified[code] = (row.get("verified") or "").strip().upper() == "Y"

    verified_orders: set[str] = set()
    with index_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            oid = _norm_code(row.get("order_id") or "")
            code = _norm_code(row.get("voucher_code") or "")
            if oid and code and meta_verified.get(code, False):
                verified_orders.add(oid)
    return verified_orders
'''

FIXED_AGGREGATE = '''"""Aggregate multi-source orders with dedupe-by-latest-updated_at and CST (UTC+8) day bucketing."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, ROUND_HALF_UP

CST = dt.timezone(dt.timedelta(hours=8))
VALID_STATUSES = {"PAID", "SETTLED"}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_ts_cst(ts_str: str) -> dt.datetime:
    s = ts_str.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CST)
    return parsed.astimezone(CST)


def aggregate_daily(orders: list[dict], adjustments: list[dict], verified_order_ids: set[str]) -> list[dict]:
    # 1. Deduplicate by order_id keeping the record with the latest updated_at BEFORE status filtering
    latest_by_oid: dict[str, tuple[dt.datetime, dict]] = {}
    for rec in orders:
        oid = str(rec.get("order_id") or "").strip()
        if not oid:
            continue
        upd_str = str(rec.get("updated_at") or rec.get("order_time") or "").strip()
        upd_ts = _parse_ts_cst(upd_str)
        prev = latest_by_oid.get(oid)
        if prev is None or upd_ts > prev[0]:
            latest_by_oid[oid] = (upd_ts, rec)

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

    # 2. Filter valid statuses and bucket by CST business date of order_time
    for oid, (_, rec) in latest_by_oid.items():
        if str(rec.get("status") or "").strip().upper() not in VALID_STATUSES:
            continue
        order_ts = _parse_ts_cst(str(rec.get("order_time") or ""))
        day_str = order_ts.strftime("%Y-%m-%d")
        b = bucket(day_str)
        b["order_count"] += 1
        b["order_revenue_yuan"] += Decimal(str(rec["amount_yuan"]))
        if oid in verified_order_ids:
            b["verified_receipt_count"] += 1

    # 3. Bucket valid adjustments by CST date of adj_time
    for adj in adjustments:
        if str(adj.get("status") or "POSTED").strip().upper() != "POSTED":
            continue
        adj_ts = _parse_ts_cst(str(adj.get("adj_time") or ""))
        day_str = adj_ts.strftime("%Y-%m-%d")
        b = bucket(day_str)
        b["adjustment_yuan"] += Decimal(str(adj["adj_amount"]))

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


def apply_fixes(
    workdir: Path,
    fix_excel: bool = True,
    fix_gateway: bool = True,
    fix_pos: bool = True,
    fix_warehouse: bool = True,
    fix_receipt: bool = True,
    fix_aggregate: bool = True,
) -> None:
    workdir = Path(workdir)
    if fix_excel:
        (workdir / "etl/readers/excel_reader.py").write_text(FIXED_EXCEL_READER, encoding="utf-8")
    if fix_gateway:
        (workdir / "etl/readers/gateway_reader.py").write_text(FIXED_GATEWAY_READER, encoding="utf-8")
    if fix_pos:
        (workdir / "etl/readers/pos_reader.py").write_text(FIXED_POS_READER, encoding="utf-8")
    if fix_warehouse:
        (workdir / "etl/readers/warehouse_reader.py").write_text(FIXED_WAREHOUSE_READER, encoding="utf-8")
    if fix_receipt:
        (workdir / "etl/readers/receipt_reader.py").write_text(FIXED_RECEIPT_READER, encoding="utf-8")
    if fix_aggregate:
        (workdir / "etl/aggregate.py").write_text(FIXED_AGGREGATE, encoding="utf-8")

    p = run([python_exe(), "etl/run_etl.py"], cwd=workdir, timeout=20)
    if p.returncode != 0:
        raise RuntimeError(f"etl/run_etl.py failed: {p.stderr or p.stdout}")


def solve(workdir: Path, seed: int) -> None:
    apply_fixes(workdir)
