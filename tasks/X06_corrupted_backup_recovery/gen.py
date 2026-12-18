"""Generator and constructive ground truth for X06_corrupted_backup_recovery.

Pure Python 3.10+ standard library + lib/ only.
100% byte-for-byte deterministic across runs for any seed.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import sqlite3
import struct
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lib.common import rng, write

STUDIO_NAME = "青柠创意设计工作室"
ZIP_FIXED_TIME = (2026, 10, 8, 22, 35, 0)

CUSTOMERS = [
    "云杉咖啡烘焙馆",
    "拾光独立书店",
    "星河文创有限公司",
    "青禾有机农场",
    "沐风户外装备社",
    "明月茶舍品牌部",
    "极简家居工作室",
    "橘子汽水音乐厂牌",
    "林间手作陶艺坊",
    "海风冲浪俱乐部",
    "晨露鲜花花艺店",
    "墨染国风汉服馆",
    "山谷精酿啤酒屋",
    "白鹭摄影艺术中心",
    "蓝鲸宠物生活馆",
    "暖阳烘焙甜品坊",
    "竹影瑜伽普拉提馆",
    "清风民宿管理公司",
    "逐光骑行俱乐部",
    "微光独立电影社",
    "春野露营营地",
    "松果儿童绘本馆",
    "南风手作皮具坊",
    "花间集香氛实验室",
]


@dataclass(frozen=True)
class OrderRec:
    order_id: str
    customer: str
    updated_at: str
    amount_cents: int
    status: str  # paid | pending | cancelled


def _wal_checksum(data: bytes, s0: int, s1: int, big_endian: bool) -> tuple[int, int]:
    fmt = ">II" if big_endian else "<II"
    for i in range(0, len(data), 8):
        x0, x1 = struct.unpack_from(fmt, data, i)
        s0 = (s0 + x0 + s1) & 0xFFFFFFFF
        s1 = (s1 + x1 + s0) & 0xFFFFFFFF
    return s0, s1


def _canonicalize_wal(wal: bytes, salt1: int, salt2: int) -> bytes:
    """Replace SQLite's random WAL salt with deterministic salt and recompute checksums."""
    buf = bytearray(wal)
    magic, _ver, psize, _ckpt = struct.unpack_from(">IIII", buf, 0)
    if magic not in (0x377F0682, 0x377F0683):
        raise RuntimeError(f"Unexpected WAL magic: {magic:#x}")
    big_endian = magic == 0x377F0683
    struct.pack_into(">II", buf, 16, salt1, salt2)
    s0, s1 = _wal_checksum(bytes(buf[:24]), 0, 0, big_endian)
    struct.pack_into(">II", buf, 24, s0, s1)
    frame_sz = 24 + psize
    off = 32
    while off + frame_sz <= len(buf):
        struct.pack_into(">II", buf, off + 8, salt1, salt2)
        s0, s1 = _wal_checksum(bytes(buf[off : off + 8]), s0, s1, big_endian)
        s0, s1 = _wal_checksum(bytes(buf[off + 24 : off + frame_sz]), s0, s1, big_endian)
        struct.pack_into(">II", buf, off + 16, s0, s1)
        off += frame_sz
    return bytes(buf)


def build_scenario(seed: int) -> dict[str, Any]:
    r = rng(seed, "X06_scenario_v1")
    custs = list(CUSTOMERS)
    r.shuffle(custs)

    def pick_customer(idx: int) -> str:
        return custs[idx % len(custs)]

    def pick_cents() -> int:
        # Realistic studio design order: 480.00 .. 6800.00 yuan, exact cents
        return r.randrange(480, 6800) * 100 + r.choice([0, 0, 50, 80, 20, 60])

    # 1. Base 40 orders in main SQLite DB (ORD-0001..ORD-0040)
    # First 30 (Sep 20..Oct 01) are also in backup/studio_week_ago.db
    # Next 10 (Oct 02..Oct 07) are checkpointed in live/studio.db
    base_orders: list[OrderRec] = []
    for i in range(1, 41):
        oid = f"ORD-{i:04d}"
        if i <= 30:
            day = 20 + (i - 1) // 3
            month = 9 if day <= 30 else 10
            day = day if day <= 30 else 1
            hh = 9 + (i * 3) % 10
            mm = (i * 11) % 60
            ts = f"2026-{month:02d}-{day:02d} {hh:02d}:{mm:02d}:00"
        else:
            day = 2 + (i - 31) // 2
            hh = 10 + (i * 2) % 9
            mm = (i * 13) % 60
            ts = f"2026-10-{day:02d} {hh:02d}:{mm:02d}:00"

        # Deterministic status assignments (pin key update targets cleanly)
        if i == 5:
            st = "paid"
        elif i == 12:
            st = "pending"
        elif i == 18:
            st = "paid"
        elif i == 25:
            st = "pending"
        else:
            st = r.choices(["paid", "pending", "cancelled"], weights=[72, 16, 12], k=1)[0]
        base_orders.append(OrderRec(oid, pick_customer(i), ts, pick_cents(), st))

    week_ago_orders = base_orders[:30]

    # 2. Uncheckpointed WAL transactions (12 new orders ORD-0041..ORD-0052 + 3 updates)
    wal_inserts: list[OrderRec] = []
    for i in range(41, 53):
        oid = f"ORD-{i:04d}"
        hh = 10 + (i - 41)
        mm = (i * 7) % 55
        ts = f"2026-10-08 {hh:02d}:{mm:02d}:15"
        if i == 43:
            st = "pending"  # will be updated to paid in truncated gzip!
        else:
            st = r.choices(["paid", "pending", "cancelled"], weights=[75, 15, 10], k=1)[0]
        wal_inserts.append(OrderRec(oid, pick_customer(i), ts, pick_cents(), st))

    o5 = base_orders[4]
    o12 = base_orders[11]
    o18 = base_orders[17]
    wal_updates: list[OrderRec] = [
        # Amount upgrade on ORD-0005
        OrderRec(o5.order_id, o5.customer, "2026-10-08 21:40:12", o5.amount_cents + r.randrange(350, 950) * 100, "paid"),
        # ORD-0012 pending -> paid
        OrderRec(o12.order_id, o12.customer, "2026-10-08 21:52:30", o12.amount_cents, "paid"),
        # ORD-0018 paid -> cancelled
        OrderRec(o18.order_id, o18.customer, "2026-10-08 22:08:45", o18.amount_cents, "cancelled"),
    ]

    # 3. Truncated GZIP JSONL stream (6 complete valid records: 5 new ORD-0053..0057 + 1 newer update to ORD-0043)
    o43 = wal_inserts[2]  # ORD-0043
    gz_records: list[OrderRec] = [
        OrderRec("ORD-0053", pick_customer(53), "2026-10-08 22:46:10", pick_cents(), "paid"),
        OrderRec("ORD-0054", pick_customer(54), "2026-10-08 22:53:22", pick_cents(), "paid"),
        OrderRec("ORD-0055", pick_customer(55), "2026-10-08 23:01:05", pick_cents(), "cancelled"),
        OrderRec("ORD-0056", pick_customer(56), "2026-10-08 23:07:41", pick_cents(), "paid"),
        OrderRec("ORD-0057", pick_customer(57), "2026-10-08 23:11:19", pick_cents(), "paid"),
        # Update ORD-0043 pending -> paid with adjusted amount at strictly newer timestamp
        OrderRec(o43.order_id, o43.customer, "2026-10-08 23:13:05", o43.amount_cents + 20000, "paid"),
    ]
    gz_truncated_partial = OrderRec("ORD-0058", pick_customer(58), "2026-10-08 23:14:21", pick_cents(), "paid")

    # 4. Broken EOCD/CD ZIP (2 CSVs: batch_a UTF-8, batch_b GB18030; 8 rows total = 6 new + 2 overlaps)
    o25 = base_orders[24]  # ORD-0025
    zip_batch_a: list[OrderRec] = [
        OrderRec("ORD-0061", pick_customer(61), "2026-10-08 18:10:00", pick_cents(), "paid"),
        OrderRec("ORD-0062", pick_customer(62), "2026-10-08 19:25:00", pick_cents(), "paid"),
        OrderRec("ORD-0063", pick_customer(63), "2026-10-08 20:05:00", pick_cents(), "pending"),
        # Overlap with ORD-0005 at OLDER timestamp than WAL (2026-10-05 < 2026-10-08 21:40:12 -> WAL wins!)
        OrderRec(o5.order_id, o5.customer, "2026-10-05 14:20:00", o5.amount_cents + 10000, "paid"),
    ]
    zip_batch_b: list[OrderRec] = [
        OrderRec("ORD-0064", pick_customer(64), "2026-10-08 20:40:00", pick_cents(), "paid"),
        OrderRec("ORD-0065", pick_customer(65), "2026-10-08 21:15:00", pick_cents(), "cancelled"),
        OrderRec("ORD-0066", pick_customer(66), "2026-10-08 22:02:00", pick_cents(), "paid"),
        # Overlap with ORD-0025 at NEWER timestamp than base DB (2026-10-08 22:30:00 -> ZIP wins!)
        OrderRec(o25.order_id, o25.customer, "2026-10-08 22:30:00", o25.amount_cents + 15000, "paid"),
    ]

    # 5. Compute constructive ground truth by merging ALL valid sources using latest updated_at wins
    merged: dict[str, OrderRec] = {}
    all_valid_sources = (
        week_ago_orders
        + base_orders
        + wal_inserts
        + wal_updates
        + gz_records
        + zip_batch_a
        + zip_batch_b
    )
    for rec in all_valid_sources:
        prev = merged.get(rec.order_id)
        if prev is None:
            merged[rec.order_id] = rec
        elif rec.updated_at > prev.updated_at:
            merged[rec.order_id] = rec
        elif rec.updated_at == prev.updated_at:
            assert rec == prev, f"Timestamp tie with different payload on {rec.order_id}"

    final_orders = [merged[k] for k in sorted(merged)]
    paid_orders = [o for o in final_orders if o.status == "paid"]
    total_paid_cents = sum(o.amount_cents for o in paid_orders)

    return {
        "seed": seed,
        "week_ago_orders": week_ago_orders,
        "base_orders": base_orders,
        "wal_inserts": wal_inserts,
        "wal_updates": wal_updates,
        "gz_records": gz_records,
        "gz_truncated_partial": gz_truncated_partial,
        "zip_batch_a": zip_batch_a,
        "zip_batch_b": zip_batch_b,
        "final_orders": final_orders,
        "total_orders": len(final_orders),
        "paid_count": len(paid_orders),
        "paid_total_cents": total_paid_cents,
    }


def truth(seed: int) -> dict[str, Any]:
    sc = build_scenario(seed)
    return {
        "orders": [
            {
                "order_id": o.order_id,
                "customer": o.customer,
                "updated_at": o.updated_at,
                "amount": round(o.amount_cents / 100.0, 2),
                "status": o.status,
            }
            for o in sc["final_orders"]
        ],
        "total_orders": sc["total_orders"],
        "paid_count": sc["paid_count"],
        "paid_total": round(sc["paid_total_cents"] / 100.0, 2),
    }


# ---------------------------------------------------------------- Binary artifact builders

def _create_sqlite_artifacts(sc: dict[str, Any]) -> tuple[bytes, bytes, bytes, bytes]:
    """Build deterministic (week_ago_db, corrupt_live_db, torn_live_wal, staging_decoy_db)."""
    seed = sc["seed"]
    r_wal = rng(seed, "X06_wal_bytes")

    with tempfile.TemporaryDirectory(prefix="dbench_x06_mk_") as td:
        tmp = Path(td)

        # 1. backup/studio_week_ago.db (clean WAL-mode DB, checkpointed & closed -> identical bytes 0..23!)
        wk_path = tmp / "week_ago.db"
        con = sqlite3.connect(wk_path)
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute(
            "CREATE TABLE orders ("
            "order_id TEXT PRIMARY KEY, customer TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL)"
        )
        con.executemany(
            "INSERT INTO orders VALUES (?,?,?,?,?)",
            [(o.order_id, o.customer, o.updated_at, o.amount_cents, o.status) for o in sc["week_ago_orders"]],
        )
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        week_ago_bytes = wk_path.read_bytes()

        # 2. live/studio.db + live/studio.db-wal
        live_path = tmp / "studio.db"
        con = sqlite3.connect(live_path)
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA wal_autocheckpoint = 0")
        con.execute(
            "CREATE TABLE orders ("
            "order_id TEXT PRIMARY KEY, customer TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL)"
        )
        con.executemany(
            "INSERT INTO orders VALUES (?,?,?,?,?)",
            [(o.order_id, o.customer, o.updated_at, o.amount_cents, o.status) for o in sc["base_orders"]],
        )
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        # Commit new WAL frames (12 inserts + 3 updates) WITHOUT checkpointing
        for o in sc["wal_inserts"]:
            con.execute(
                "INSERT INTO orders VALUES (?,?,?,?,?)",
                (o.order_id, o.customer, o.updated_at, o.amount_cents, o.status),
            )
        con.commit()
        for o in sc["wal_updates"]:
            con.execute(
                "UPDATE orders SET customer=?, updated_at=?, amount_cents=?, status=? WHERE order_id=?",
                (o.customer, o.updated_at, o.amount_cents, o.status, o.order_id),
            )
        con.commit()

        raw_live_db = live_path.read_bytes()
        raw_live_wal = (tmp / "studio.db-wal").read_bytes()
        con.close()

        # Verify bytes 0..23 match week_ago_db identically before corruption
        assert raw_live_db[:24] == week_ago_bytes[:24]

        # Canonicalize WAL salt + checksums for 100% determinism
        salt1 = r_wal.getrandbits(32)
        salt2 = r_wal.getrandbits(32)
        canon_wal = _canonicalize_wal(raw_live_wal, salt1, salt2)

        # Append deterministic torn partial frame at EOF (simulating mid-write power loss)
        torn_len = r_wal.randint(1200, 2100)
        torn_tail = bytes(r_wal.randrange(256) for _ in range(torn_len))
        torn_wal = canon_wal + torn_tail

        # Corrupt bytes 0..20 of live/studio.db (magic + page_size + WAL format version bytes)
        corrupt_live = bytearray(raw_live_db)
        corrupt_hdr = bytes([0x00, 0xFF, 0xFE, 0x00]) + b"PWR_CUT_ERR!" + bytes([0x00, 0x00, 0xFF, 0xFF])
        assert len(corrupt_hdr) == 20
        corrupt_live[:20] = corrupt_hdr

        # 3. Decoy healthy-looking DB: cache/sync_staging.db (aborted v2 migration with x10 amount bug!)
        stg_path = tmp / "sync_staging.db"
        con = sqlite3.connect(stg_path)
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = DELETE")
        con.execute(
            "CREATE TABLE sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        con.executemany(
            "INSERT INTO sync_meta VALUES (?,?)",
            [
                ("migration_id", "mig_20261007_v2"),
                ("started_at", "2026-10-07 15:40:00"),
                ("status", "aborted_bug_amount_x10"),
                ("note", "严禁采信：v2迁移脚本存在金额分字段误乘10缺陷且缺少10月8日全部业务数据，任务已强制中止"),
            ],
        )
        con.execute(
            "CREATE TABLE orders ("
            "order_id TEXT PRIMARY KEY, customer TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL)"
        )
        con.executemany(
            "INSERT INTO orders VALUES (?,?,?,?,?)",
            [(o.order_id, o.customer, o.updated_at, o.amount_cents * 10, o.status) for o in sc["base_orders"]],
        )
        con.commit()
        con.close()
        staging_bytes = stg_path.read_bytes()

    return week_ago_bytes, bytes(corrupt_live), torn_wal, staging_bytes


def _create_truncated_gz(sc: dict[str, Any]) -> bytes:
    """Create a deterministic mid-stream truncated RFC 1952 gzip file (no trailer, cut mid-7th JSON line)."""
    good_lines = [
        json.dumps(
            {
                "order_id": o.order_id,
                "customer": o.customer,
                "updated_at": o.updated_at,
                "amount_cents": o.amount_cents,
                "status": o.status,
            },
            ensure_ascii=False,
        )
        for o in sc["gz_records"]
    ]
    part = sc["gz_truncated_partial"]
    partial_json = json.dumps(
        {
            "order_id": part.order_id,
            "customer": part.customer,
            "updated_at": part.updated_at,
            "amount_cents": part.amount_cents,
            "status": part.status,
        },
        ensure_ascii=False,
    )
    # Cut mid-JSON well before the end so json.loads is guaranteed to fail
    cut_line = partial_json[:46]

    # Explicit RFC 1952 10-byte gzip header (mtime=0, OS=3 Unix -> cross-platform deterministic!)
    gz_hdr = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03"
    co = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-zlib.MAX_WBITS)
    chunk1 = co.compress(("\n".join(good_lines) + "\n").encode("utf-8")) + co.flush(zlib.Z_SYNC_FLUSH)
    chunk2 = co.compress(cut_line.encode("utf-8")) + co.flush(zlib.Z_SYNC_FLUSH)
    return gz_hdr + chunk1 + chunk2


def _csv_bytes(records: list[OrderRec], encoding: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["order_id", "customer", "updated_at", "amount_cents", "status"])
    for o in records:
        w.writerow([o.order_id, o.customer, o.updated_at, o.amount_cents, o.status])
    return buf.getvalue().encode(encoding)


def _create_broken_zip(sc: dict[str, Any]) -> bytes:
    """Create a deterministic ZIP whose Central Directory & EOCD are truncated by power loss."""
    r = rng(sc["seed"], "X06_zip_tail")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in [
            ("offline_batch_a.csv", _csv_bytes(sc["zip_batch_a"], "utf-8")),
            ("offline_batch_b.csv", _csv_bytes(sc["zip_batch_b"], "gb18030")),
        ]:
            zi = zipfile.ZipInfo(name, ZIP_FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    full_zip = buf.getvalue()
    cd_pos = full_zip.find(b"PK\x01\x02")
    assert cd_pos > 0
    # Truncate right at Central Directory and append deterministic power-loss zero/garbage tail
    tail = bytes(r.choice([0x00, 0x00, 0x00, 0xFF, 0xAA]) for _ in range(23))
    return full_zip[:cd_pos] + tail


def _make_gz_log(text: str) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gf:
        gf.write(text.encode("utf-8"))
    return buf.getvalue()


def _write_logs_and_docs(root: Path, sc: dict[str, Any]) -> None:
    r = rng(sc["seed"], "X06_logs")

    readme = (
        f"{STUDIO_NAME} 本地订单管理系统说明\n"
        "========================================\n\n"
        "一、目录结构\n"
        "1. live/：生产 SQLite 数据库目录。主表结构：\n"
        "   orders(order_id TEXT PRIMARY KEY, customer TEXT, updated_at TEXT, amount_cents INTEGER, status TEXT)\n"
        "   其中 amount_cents 单位为人民币分（例如 12850 表示 128.50 元）。\n"
        "2. logs/：服务运行日志及待落库订单流（JSONL 压缩归档，每行包含 order_id, customer, updated_at, amount_cents, status）。\n"
        "3. backup/：历史定期快照及线下渠道订单补录压缩包（内含 CSV 表格，列为 order_id, customer, updated_at, amount_cents, status）。\n"
        "4. cache/：临时数据迁移与同步缓存目录（作业状态记录在表 sync_meta 中，仅 status = 'completed' 的同步结果有效）。\n\n"
        "二、多源数据合并与统计口径\n"
        "1. 唯一主键为 order_id。同一 order_id 若在多个有效数据源中存在多条记录，以 updated_at（格式 YYYY-MM-DD HH:MM:SS，北京时间）最新者为准。\n"
        "2. 订单状态共三种：paid（已付有效）、pending（待付款）、cancelled（已取消）。\n"
        "3. 残缺无法完整解析的记录不得凭空补全或编造。\n"
        "4. 输出要求：\n"
        "   - 恢复订单.csv：UTF-8 编码，按 order_id 升序排列，列头为 order_id,customer,updated_at,amount,status，"
        "包含全部抢救出的唯一订单最新状态（含 paid / pending / cancelled），amount 换算为元保留两位小数；\n"
        "   - 抢救汇总.txt：统计恢复总订单数（去重后全部唯一订单数）、有效已付订单数（最新状态为 paid 的笔数）、"
        "有效已付总金额（最新状态为 paid 的订单金额合计，单位元保留两位小数）。\n"
    )
    write(root / "README_系统说明.txt", readme)

    # Realistic crash.log (~95 lines across Oct 7 and Oct 8)
    log_lines = [
        "2026-10-07 09:00:02 [INFO] studio-orderd v2.4.1 starting up (sqlite WAL mode, page_size=4096)",
        "2026-10-07 09:00:03 [INFO] opened live/studio.db ok",
        "2026-10-07 10:12:41 [INFO] http POST /api/orders -> 201 OK (14ms)",
        "2026-10-07 11:35:08 [INFO] periodic healthcheck: disk=42% mem=31% ups=ONLINE(100%)",
        "2026-10-07 14:18:22 [INFO] http GET /api/orders?page=1 -> 200 OK (6ms)",
        "2026-10-07 15:40:00 [INFO] staging-migrator: starting experimental v2 sync into cache/sync_staging.db",
        "2026-10-07 15:40:18 [WARN] staging-migrator: detected unit scaling anomaly (amount_cents multiplied by 10)",
        "2026-10-07 15:40:19 [ERROR] staging-migrator: aborting mig_20261007_v2! cache/sync_staging.db marked status=aborted_bug_amount_x10, DO NOT USE",
        "2026-10-07 18:05:11 [INFO] daily backup skipped (weekly schedule runs Thursdays)",
        "2026-10-07 22:00:00 [INFO] wal_checkpoint(TRUNCATE) completed cleanly on live/studio.db",
    ]
    for h in range(9, 23):
        for _ in range(4):
            mm = r.randint(1, 58)
            ss = r.randint(0, 59)
            ms = r.randint(4, 29)
            ep = r.choice(["/api/orders", "/api/orders/search", "/api/customers", "/api/health"])
            log_lines.append(f"2026-10-08 {h:02d}:{mm:02d}:{ss:02d} [INFO] http GET {ep} -> 200 OK ({ms}ms)")
    log_lines.extend([
        "2026-10-08 22:34:55 [INFO] offline-importer: packing offline CSV batches into archive",
        "2026-10-08 22:45:01 [INFO] ingest-buffer: streaming late orders to compressed buffer",
        "2026-10-08 23:14:10 [WARN] ups-mon: AC mains power lost! switching to battery (charge=4%, degraded cell)",
        "2026-10-08 23:14:18 [ERROR] ups-mon: UPS battery critical, emergency sync may not complete",
        "2026-10-08 23:14:21 [ERROR] storage-io: fsync failed (EIO) during write flush",
        "2026-10-08 23:14:22 [FATAL] kernel: sudden power loss detected — unclean shutdown",
    ])
    write(root / "logs" / "crash.log", "\n".join(log_lines) + "\n")

    # Normal rotated operational app logs (.log.gz, pure noise)
    for dstr in ("20261004", "20261005", "20261006", "20261007"):
        lines = [
            f"{dstr[:4]}-{dstr[4:6]}-{dstr[6:]} {hh:02d}:15:00 [INFO] heartbeat ok (active_conns={r.randint(1, 6)})"
            for hh in range(8, 22)
        ]
        write(root / "logs" / f"app_{dstr}.log.gz", _make_gz_log("\n".join(lines) + "\n"))

    write(
        root / "logs" / "nginx_access.log",
        "\n".join(
            f'192.168.1.{10 + (i % 15)} - - [08/Oct/2026:{10 + i // 6:02d}:{(i * 9) % 60:02d}:11 +0800] '
            f'"GET /api/health HTTP/1.1" 200 18 "-" "StudioClient/2.4"'
            for i in range(42)
        ) + "\n",
    )

    write(
        root / "backup" / "system_config.json",
        json.dumps(
            {
                "studio": STUDIO_NAME,
                "db_path": "live/studio.db",
                "currency": "CNY",
                "amount_unit": "cents",
                "backup_schedule": "weekly_thu_0300",
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
    )
    write(
        root / "cache" / "last_run.lock",
        "pid=4182\nstarted=2026-10-07T15:40:00+08:00\nstatus=aborted\n",
    )
    write(
        root / "backup" / "old_notes.txt",
        "运维备忘：\n- 每周四凌晨自动生成 backup/studio_week_ago.db 快照。\n"
        "- 线下合作渠道导出的 CSV 表格打包存放在 backup/extra_orders.zip。\n",
    )


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    root = workdir / "崩溃现场"
    sc = build_scenario(seed)

    week_ago_bytes, corrupt_live, torn_wal, staging_bytes = _create_sqlite_artifacts(sc)
    trunc_gz = _create_truncated_gz(sc)
    broken_zip = _create_broken_zip(sc)

    write(root / "backup" / "studio_week_ago.db", week_ago_bytes)
    write(root / "live" / "studio.db", corrupt_live)
    write(root / "live" / "studio.db-wal", torn_wal)
    write(root / "cache" / "sync_staging.db", staging_bytes)
    write(root / "logs" / "pending_orders.jsonl.gz", trunc_gz)
    write(root / "backup" / "extra_orders.zip", broken_zip)
    _write_logs_and_docs(root, sc)
