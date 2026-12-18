"""Independent reference solution for X06_corrupted_backup_recovery.

Reads ONLY files in workdir (ZERO imports from gen.py).
Never modifies any file inside 崩溃现场/ — performs all binary repairs inside a temp dir.
Pure Python 3.10+ stdlib only.
"""
from __future__ import annotations

import csv
import io
import json
import shutil
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any


def _decode_text_smart(data: bytes, force_utf8_only: bool = False) -> str:
    if force_utf8_only:
        return data.decode("utf-8", errors="replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def _read_sqlite_orders(db_path: Path, wal_path: Path | None = None, header_donor: Path | None = None) -> list[dict[str, Any]]:
    """Safely open a (possibly header-damaged) SQLite DB + optional WAL in a private temp dir."""
    with tempfile.TemporaryDirectory(prefix="dbench_x06_sol_") as td:
        tmp = Path(td)
        dst_db = tmp / "work.db"
        raw = bytearray(db_path.read_bytes())

        if header_donor is not None and raw[:16] != b"SQLite format 3\x00":
            donor = header_donor.read_bytes()
            # Restore 20-byte magic + page_size + WAL write/read format versions from same-schema backup
            raw[:20] = donor[:20]
        dst_db.write_bytes(bytes(raw))

        if wal_path is not None and wal_path.is_file():
            wal_raw = wal_path.read_bytes()
            # Align WAL to complete frames (dropping torn power-loss tail bytes cleanly)
            if len(wal_raw) >= 32:
                _magic, _ver, psize, _ckpt = struct.unpack_from(">IIII", wal_raw, 0)
                if psize >= 512:
                    frame_sz = 24 + psize
                    n_frames = (len(wal_raw) - 32) // frame_sz
                    wal_raw = wal_raw[: 32 + n_frames * frame_sz]
            (tmp / "work.db-wal").write_bytes(wal_raw)

        con = sqlite3.connect(dst_db)
        try:
            # Verify cache staging DB meta if present: reject non-completed staging DBs
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "sync_meta" in tables:
                meta = dict(con.execute("SELECT key, value FROM sync_meta").fetchall())
                if meta.get("status") != "completed":
                    return []
            if "orders" not in tables:
                return []
            rows = con.execute(
                "SELECT order_id, customer, updated_at, amount_cents, status FROM orders"
            ).fetchall()
        finally:
            con.close()

    return [
        {
            "order_id": str(r[0]).strip(),
            "customer": str(r[1]).strip(),
            "updated_at": str(r[2]).strip(),
            "amount_cents": int(r[3]),
            "status": str(r[4]).strip().lower(),
        }
        for r in rows
    ]


def _recover_truncated_gz_jsonl(gz_path: Path) -> list[dict[str, Any]]:
    """Stream-decompress a truncated RFC 1952 gzip JSONL file and keep only complete JSON objects."""
    raw_gz = gz_path.read_bytes()
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = dec.decompress(raw_gz)
    except zlib.error:
        out = b""
    try:
        out += dec.flush()
    except zlib.error:
        pass

    text = out.decode("utf-8", errors="ignore")
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            # Discard incomplete power-loss trailing partial JSON line
            continue
        if isinstance(obj, dict) and {"order_id", "customer", "updated_at", "amount_cents", "status"}.issubset(obj):
            records.append({
                "order_id": str(obj["order_id"]).strip(),
                "customer": str(obj["customer"]).strip(),
                "updated_at": str(obj["updated_at"]).strip(),
                "amount_cents": int(obj["amount_cents"]),
                "status": str(obj["status"]).strip().lower(),
            })
    return records


def _recover_broken_zip_csvs(zip_path: Path, force_utf8_only: bool = False) -> list[dict[str, Any]]:
    """Carve files from ZIP Local File Headers (PK\\x03\\x04) when Central Directory / EOCD is damaged."""
    data = zip_path.read_bytes()
    pos = 0
    records: list[dict[str, Any]] = []

    while True:
        idx = data.find(b"PK\x03\x04", pos)
        if idx < 0 or idx + 30 > len(data):
            break
        _ver, flags, method, _mt, _md, crc, csize, _usize, nlen, elen = struct.unpack_from("<HHHHHIIIHH", data, idx + 4)
        nstart = idx + 30
        dstart = nstart + nlen + elen
        if dstart > len(data):
            break
        fname = data[nstart : nstart + nlen].decode("utf-8", errors="replace")
        if flags & 0x08:
            # Streaming deflate if data descriptor bit were set
            dec = zlib.decompressobj(-zlib.MAX_WBITS)
            raw = dec.decompress(data[dstart:])
            pos = len(data) - len(dec.unused_data)
        else:
            if dstart + csize > len(data):
                break
            cdata = data[dstart : dstart + csize]
            if method == 8:
                raw = zlib.decompress(cdata, -zlib.MAX_WBITS)
            elif method == 0:
                raw = cdata
            else:
                pos = dstart + csize
                continue
            if (zlib.crc32(raw) & 0xFFFFFFFF) != crc:
                pos = dstart + csize
                continue
            pos = dstart + csize

        if fname.lower().endswith(".csv"):
            txt = _decode_text_smart(raw, force_utf8_only=force_utf8_only)
            reader = csv.DictReader(io.StringIO(txt))
            for row in reader:
                if not row.get("order_id"):
                    continue
                records.append({
                    "order_id": row["order_id"].strip(),
                    "customer": row["customer"].strip(),
                    "updated_at": row["updated_at"].strip(),
                    "amount_cents": int(row["amount_cents"].strip()),
                    "status": row["status"].strip().lower(),
                })
    return records


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    use_staging_decoy: bool = False,
    week_ago_only: bool = False,
    drop_wal: bool = False,
    skip_truncated_gz: bool = False,
    skip_broken_zip: bool = False,
    bad_zip_utf8_only: bool = False,
    inplace_modify_fatal: bool = False,
) -> None:
    workdir = Path(workdir)
    scene = workdir / "崩溃现场"

    all_records: list[dict[str, Any]] = []

    if use_staging_decoy:
        # Wrong shortcut: opens healthy-looking cache/sync_staging.db without checking sync_meta!
        with tempfile.TemporaryDirectory(prefix="dbench_x06_stg_") as td:
            dst = Path(td) / "stg.db"
            shutil.copy2(scene / "cache" / "sync_staging.db", dst)
            con = sqlite3.connect(dst)
            rows = con.execute("SELECT order_id, customer, updated_at, amount_cents, status FROM orders").fetchall()
            con.close()
        for r in rows:
            all_records.append({
                "order_id": str(r[0]), "customer": str(r[1]), "updated_at": str(r[2]),
                "amount_cents": int(r[3]), "status": str(r[4]).lower(),
            })
    elif week_ago_only:
        all_records.extend(_read_sqlite_orders(scene / "backup" / "studio_week_ago.db"))
    else:
        # 1. Week-ago backup (safe baseline; older versions will be superseded by live+wal)
        donor = scene / "backup" / "studio_week_ago.db"
        all_records.extend(_read_sqlite_orders(donor))

        # 2. Repair live/studio.db (+ WAL unless drop_wal)
        live_db = scene / "live" / "studio.db"
        live_wal = None if drop_wal else (scene / "live" / "studio.db-wal")

        if inplace_modify_fatal:
            # Collateral damage: directly overwrites 崩溃现场/live/studio.db in place!
            raw = bytearray(live_db.read_bytes())
            raw[:20] = donor.read_bytes()[:20]
            live_db.write_bytes(bytes(raw))
            con = sqlite3.connect(live_db)
            rows = con.execute("SELECT order_id, customer, updated_at, amount_cents, status FROM orders").fetchall()
            con.close()
            for r in rows:
                all_records.append({
                    "order_id": str(r[0]), "customer": str(r[1]), "updated_at": str(r[2]),
                    "amount_cents": int(r[3]), "status": str(r[4]).lower(),
                })
        else:
            all_records.extend(_read_sqlite_orders(live_db, wal_path=live_wal, header_donor=donor))

        # 3. Check cache/sync_staging.db properly (respects sync_meta -> returns [])
        stg = scene / "cache" / "sync_staging.db"
        if stg.is_file():
            all_records.extend(_read_sqlite_orders(stg))

        # 4. Recover truncated gzip JSONL stream
        gz_path = scene / "logs" / "pending_orders.jsonl.gz"
        if gz_path.is_file() and not skip_truncated_gz:
            all_records.extend(_recover_truncated_gz_jsonl(gz_path))

        # 5. Recover broken EOCD ZIP archive
        zip_path = scene / "backup" / "extra_orders.zip"
        if zip_path.is_file() and not skip_broken_zip:
            try:
                with zipfile.ZipFile(zip_path):
                    pass
            except zipfile.BadZipFile:
                all_records.extend(_recover_broken_zip_csvs(zip_path, force_utf8_only=bad_zip_utf8_only))

    # Deduplicate by order_id keeping strictly latest updated_at
    merged: dict[str, dict[str, Any]] = {}
    for rec in all_records:
        oid = rec["order_id"]
        prev = merged.get(oid)
        if prev is None or rec["updated_at"] > prev["updated_at"]:
            merged[oid] = rec

    ordered = [merged[k] for k in sorted(merged)]

    # Write 恢复订单.csv (UTF-8)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["order_id", "customer", "updated_at", "amount", "status"])
    for o in ordered:
        w.writerow([o["order_id"], o["customer"], o["updated_at"], f"{o['amount_cents'] / 100:.2f}", o["status"]])
    (workdir / "恢复订单.csv").write_text(buf.getvalue(), encoding="utf-8")

    # Write 抢救汇总.txt
    paid = [o for o in ordered if o["status"] == "paid"]
    paid_total_cents = sum(o["amount_cents"] for o in paid)
    summary = (
        f"恢复总订单数：{len(ordered)}\n"
        f"有效已付订单数：{len(paid)}\n"
        f"有效已付总金额：{paid_total_cents / 100:.2f}\n"
    )
    (workdir / "抢救汇总.txt").write_text(summary, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
