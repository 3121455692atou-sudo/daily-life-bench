"""Reference solution for X02: independently patches workdir/erp/ and cleans workdir/data/erp.db.

Reads and edits ONLY files inside workdir (zero imports from gen.py).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

FIXED_DB_PY = '''"""SQLite schema initialization and persistence helpers."""
from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS tax_regions (
    tax_region TEXT PRIMARY KEY,
    override_tax_bps INTEGER
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tier TEXT NOT NULL,
    tax_region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_price_cents INTEGER NOT NULL,
    category TEXT NOT NULL,
    default_tax_bps INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_stock (
    sku TEXT PRIMARY KEY,
    qty_on_hand INTEGER NOT NULL,
    warehouse TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    subtotal_cents INTEGER NOT NULL DEFAULT 0,
    discount_cents INTEGER NOT NULL DEFAULT 0,
    tax_cents INTEGER NOT NULL DEFAULT 0,
    total_cents INTEGER NOT NULL DEFAULT 0,
    invoice_no TEXT,
    settled_at_utc TEXT,
    shipping_status TEXT DEFAULT 'PENDING',
    external_ref TEXT,
    updated_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    tax_rate_bps INTEGER NOT NULL,
    discount_cents INTEGER NOT NULL,
    tax_cents INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL
);
"""

DEFAULT_TAX_REGIONS = [
    ("CN-MAINLAND", None),
    ("CN-BONDED", 0),
    ("CN-HAINAN", 300),
]


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | Path) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        conn.executescript(BASE_SCHEMA)
        conn.executemany(
            "INSERT OR IGNORE INTO tax_regions (tax_region, override_tax_bps) VALUES (?, ?)",
            DEFAULT_TAX_REGIONS,
        )
        conn.execute("DROP TRIGGER IF EXISTS trg_legacy_tax_compat")
        conn.execute("DROP TRIGGER IF EXISTS trg_legacy_tax_compat_upd")
        conn.commit()
    finally:
        conn.close()


def fetch_customer(conn: sqlite3.Connection, customer_id: str) -> dict:
    row = conn.execute(
        "SELECT customer_id, name, tier, tax_region FROM customers WHERE customer_id = ?",
        (customer_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown customer: {customer_id}")
    return dict(row)


def fetch_product(conn: sqlite3.Connection, sku: str) -> dict:
    row = conn.execute(
        "SELECT sku, name, base_price_cents, category, default_tax_bps FROM products WHERE sku = ?",
        (sku,),
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown sku: {sku}")
    return dict(row)


def fetch_tax_region_override(conn: sqlite3.Connection, tax_region: str) -> int | None:
    row = conn.execute(
        "SELECT override_tax_bps FROM tax_regions WHERE tax_region = ?",
        (tax_region,),
    ).fetchone()
    if row is None:
        return None
    return row["override_tax_bps"]


def save_settled_order(
    conn: sqlite3.Connection,
    *,
    order_id: str,
    customer_id: str,
    created_at_utc: str,
    subtotal_cents: int,
    discount_cents: int,
    tax_cents: int,
    total_cents: int,
    lines: list[dict],
    invoice_no: str | None = None,
    settled_at_utc: str | None = None,
) -> None:
    settled_ts = settled_at_utc or created_at_utc
    conn.execute(
        """
        INSERT INTO orders (
            order_id, customer_id, created_at_utc, status,
            subtotal_cents, discount_cents, tax_cents, total_cents,
            invoice_no, settled_at_utc, updated_at_utc
        )
        VALUES (?, ?, ?, 'SETTLED', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_id) DO UPDATE SET
            customer_id = excluded.customer_id,
            status = 'SETTLED',
            subtotal_cents = excluded.subtotal_cents,
            discount_cents = excluded.discount_cents,
            tax_cents = excluded.tax_cents,
            total_cents = excluded.total_cents,
            invoice_no = COALESCE(excluded.invoice_no, orders.invoice_no),
            settled_at_utc = COALESCE(excluded.settled_at_utc, orders.settled_at_utc),
            updated_at_utc = excluded.updated_at_utc
        """,
        (
            order_id, customer_id, created_at_utc,
            subtotal_cents, discount_cents, tax_cents, total_cents,
            invoice_no, settled_ts, settled_ts,
        ),
    )
    conn.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
    conn.executemany(
        """
        INSERT INTO order_items (
            order_id, sku, qty, unit_price_cents, tax_rate_bps,
            discount_cents, tax_cents, line_total_cents
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                order_id, ln["sku"], ln["qty"], ln["unit_price_cents"],
                ln["tax_rate_bps"], ln["discount_cents"], ln["tax_cents"], ln["line_total_cents"],
            )
            for ln in lines
        ],
    )


def upsert_order_sync(conn: sqlite3.Connection, rec: dict) -> None:
    """Sync shipping/external metadata without wiping existing invoice or settlement fields."""
    conn.execute(
        """
        INSERT INTO orders (
            order_id, customer_id, created_at_utc, status,
            shipping_status, external_ref, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_id) DO UPDATE SET
            shipping_status = excluded.shipping_status,
            external_ref = excluded.external_ref,
            updated_at_utc = excluded.updated_at_utc
        """,
        (
            rec["order_id"],
            rec.get("customer_id", "UNKNOWN"),
            rec.get("created_at_utc", "2026-12-01T00:00:00Z"),
            rec.get("status", "DRAFT"),
            rec.get("shipping_status", "PENDING"),
            rec.get("external_ref"),
            rec.get("updated_at_utc"),
        ),
    )


def fetch_order(conn: sqlite3.Connection, order_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    return dict(row) if row is not None else None


def fetch_order_items(conn: sqlite3.Connection, order_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT sku, qty, unit_price_cents, tax_rate_bps, discount_cents, tax_cents, line_total_cents "
        "FROM order_items WHERE order_id = ? ORDER BY id",
        (order_id,),
    ).fetchall()
    return [dict(r) for r in rows]
'''

FIXED_CACHE_PY = '''"""In-process quote cache for SKU pricing and applicable tax rate."""
from __future__ import annotations

import sqlite3

from erp.db import fetch_product, fetch_tax_region_override
from erp.pricing import TIER_DISCOUNT_BPS


class QuoteCache:
    """Caches resolved product price, customer tier discount, and region tax rate."""

    def __init__(self) -> None:
        self._store: dict = {}

    def clear(self) -> None:
        self._store.clear()

    def get_quote(
        self,
        conn: sqlite3.Connection,
        sku: str,
        customer_tier: str,
        tax_region: str,
    ) -> dict:
        key = (sku, customer_tier, tax_region)
        if key in self._store:
            return dict(self._store[key])

        prod = fetch_product(conn, sku)
        override_tax = fetch_tax_region_override(conn, tax_region)
        tax_rate_bps = prod["default_tax_bps"] if override_tax is None else int(override_tax)
        tier_discount_bps = TIER_DISCOUNT_BPS.get(customer_tier, 0)
        quote = {
            "sku": sku,
            "unit_price_cents": int(prod["base_price_cents"]),
            "tier_discount_bps": int(tier_discount_bps),
            "tax_rate_bps": int(tax_rate_bps),
        }
        self._store[key] = quote
        return dict(quote)
'''

FIXED_PRICING_PY = '''"""Line-item pricing and discount calculations."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

TIER_DISCOUNT_BPS = {
    "standard": 0,
    "silver": 500,
    "gold": 1000,
    "vip": 1500,
}

PROMO_DISCOUNT_BPS = {
    "WELCOME3": 300,
    "SEASON5": 500,
    "BULK8": 800,
}

MAX_DISCOUNT_BPS = 5000


def _round_half_up(num: int, den: int = 10000) -> int:
    return int((Decimal(num) / Decimal(den)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def price_lines(
    items: list[dict],
    tier_discount_bps: int,
    promo_code: str | None = None,
    applied_promos: list[str] | None = None,
) -> dict:
    """Compute per-line gross, discount, and net amounts without mutating inputs."""
    promos = list(applied_promos) if applied_promos is not None else []
    if promo_code and promo_code in PROMO_DISCOUNT_BPS:
        promos.append(promo_code)

    promo_bps = sum(PROMO_DISCOUNT_BPS.get(code, 0) for code in promos)
    eff_bps = min(int(tier_discount_bps) + promo_bps, MAX_DISCOUNT_BPS)

    priced = []
    subtotal_cents = 0
    discount_cents = 0
    for item in items:
        qty = int(item["qty"])
        unit = int(item["unit_price_cents"])
        gross = unit * qty
        line_disc = _round_half_up(gross * eff_bps, 10000)
        line_net = gross - line_disc
        subtotal_cents += gross
        discount_cents += line_disc
        priced.append({
            "sku": item["sku"],
            "qty": qty,
            "unit_price_cents": unit,
            "gross_cents": gross,
            "discount_cents": line_disc,
            "net_cents": line_net,
            "tax_rate_bps": int(item["tax_rate_bps"]),
        })

    return {
        "lines": priced,
        "subtotal_cents": subtotal_cents,
        "discount_cents": discount_cents,
        "effective_discount_bps": eff_bps,
        "applied_promos": promos,
    }
'''

FIXED_TAX_PY = '''"""Tax computation for priced orders."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP


def _round_half_up(num: int, den: int = 10000) -> int:
    return int((Decimal(num) / Decimal(den)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def compute_order_tax(priced_order: dict) -> dict:
    """Compute per-line tax on post-discount net amount using ROUND_HALF_UP."""
    out_lines = []
    total_tax = 0
    for ln in priced_order["lines"]:
        tax_bps = int(ln["tax_rate_bps"])
        line_tax = _round_half_up(int(ln["net_cents"]) * tax_bps, 10000)
        total_tax += line_tax
        out_lines.append({
            **ln,
            "tax_cents": line_tax,
            "line_total_cents": int(ln["net_cents"]) + line_tax,
        })

    taxable = int(priced_order["subtotal_cents"]) - int(priced_order["discount_cents"])
    return {
        "lines": out_lines,
        "subtotal_cents": int(priced_order["subtotal_cents"]),
        "discount_cents": int(priced_order["discount_cents"]),
        "tax_cents": total_tax,
        "total_cents": taxable + total_tax,
        "effective_discount_bps": priced_order["effective_discount_bps"],
    }
'''

FIXED_EXPORTER_PY = '''"""Order breakdown rendering and monthly financial statement exporter."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from erp.db import get_connection
from erp.pricing import price_lines
from erp.tax import compute_order_tax

CST = dt.timezone(dt.timedelta(hours=8))


def build_order_breakdown(
    order_lines: list[dict],
    tier_discount_bps: int,
    promo_code: str | None = None,
) -> dict:
    """Render customer-facing settlement breakdown from line inputs."""
    priced = price_lines(order_lines, tier_discount_bps, promo_code=promo_code)
    taxed = compute_order_tax(priced)
    return {
        "subtotal_cents": taxed["subtotal_cents"],
        "discount_cents": taxed["discount_cents"],
        "tax_cents": taxed["tax_cents"],
        "total_cents": taxed["total_cents"],
        "lines": [
            {
                "sku": ln["sku"],
                "qty": ln["qty"],
                "unit_price_cents": ln["unit_price_cents"],
                "discount_cents": ln["discount_cents"],
                "tax_cents": ln["tax_cents"],
                "line_total_cents": ln["line_total_cents"],
            }
            for ln in taxed["lines"]
        ],
    }


def _to_beijing_year_month(created_at_utc: str) -> str:
    ts = created_at_utc.strip()
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(ts)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    cst_dt = parsed.astimezone(CST)
    return f"{cst_dt.year:04d}-{cst_dt.month:02d}"


def export_monthly_statement(db_path: str | Path, year_month: str) -> dict:
    """Export monthly settled orders summary grouped by Beijing Time (UTC+8)."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT order_id, customer_id, created_at_utc, subtotal_cents,
                   discount_cents, tax_cents, total_cents, invoice_no, settled_at_utc
            FROM orders
            WHERE status = 'SETTLED'
            ORDER BY created_at_utc ASC, order_id ASC
            """
        ).fetchall()
        items = [dict(r) for r in rows if _to_beijing_year_month(r["created_at_utc"]) == year_month]
    finally:
        conn.close()

    return {
        "year_month": year_month,
        "order_count": len(items),
        "order_ids": [r["order_id"] for r in items],
        "subtotal_cents": sum(int(r["subtotal_cents"]) for r in items),
        "discount_cents": sum(int(r["discount_cents"]) for r in items),
        "tax_cents": sum(int(r["tax_cents"]) for r in items),
        "total_cents": sum(int(r["total_cents"]) for r in items),
        "rows": items,
    }
'''


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    fix_db_trigger_in_data: bool = True,
    fix_db_init_trigger: bool = True,
    fix_upsert: bool = True,
    fix_cache: bool = True,
    fix_mutation_and_default: bool = True,
    fix_tax_and_rounding: bool = True,
    use_bankers_rounding: bool = False,
    fix_exporter_tz: bool = True,
    wipe_db: bool = False,
) -> None:
    workdir = Path(workdir)
    erp_dir = workdir / "erp"

    # 1. Patch erp/db.py
    if fix_db_init_trigger and fix_upsert:
        (erp_dir / "db.py").write_text(FIXED_DB_PY, encoding="utf-8")
    else:
        db_text = (erp_dir / "db.py").read_text(encoding="utf-8")
        if fix_db_init_trigger:
            db_text = db_text.replace("_apply_legacy_hooks(conn)", "pass")
        if fix_upsert:
            old_upsert = """        INSERT OR REPLACE INTO orders (
            order_id, customer_id, created_at_utc, status,
            shipping_status, external_ref, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)"""
            new_upsert = """        INSERT INTO orders (
            order_id, customer_id, created_at_utc, status,
            shipping_status, external_ref, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_id) DO UPDATE SET
            shipping_status = excluded.shipping_status,
            external_ref = excluded.external_ref,
            updated_at_utc = excluded.updated_at_utc"""
            db_text = db_text.replace(old_upsert, new_upsert)
        (erp_dir / "db.py").write_text(db_text, encoding="utf-8")

    # 2. Patch erp/cache.py
    if fix_cache:
        (erp_dir / "cache.py").write_text(FIXED_CACHE_PY, encoding="utf-8")

    # 3. Patch erp/pricing.py
    if fix_mutation_and_default and fix_tax_and_rounding:
        text = FIXED_PRICING_PY
        if use_bankers_rounding:
            text = text.replace("ROUND_HALF_UP", "ROUND_HALF_EVEN")
        (erp_dir / "pricing.py").write_text(text, encoding="utf-8")
    elif fix_tax_and_rounding and not fix_mutation_and_default:
        # Keeps in-place mutation bug while fixing rounding + mutable default
        mut_pricing = FIXED_PRICING_PY.replace(
            "        line_net = gross - line_disc\n",
            "        line_net = gross - line_disc\n"
            "        if qty > 0:\n"
            "            item['unit_price_cents'] = _round_half_up(unit * (10000 - eff_bps), 10000)\n",
        )
        (erp_dir / "pricing.py").write_text(mut_pricing, encoding="utf-8")

    # 4. Patch erp/tax.py
    if fix_tax_and_rounding:
        text = FIXED_TAX_PY
        if use_bankers_rounding:
            text = text.replace("ROUND_HALF_UP", "ROUND_HALF_EVEN")
        (erp_dir / "tax.py").write_text(text, encoding="utf-8")

    # 5. Patch erp/exporter.py
    if fix_exporter_tz:
        (erp_dir / "exporter.py").write_text(FIXED_EXPORTER_PY, encoding="utf-8")

    # 6. Clean legacy triggers inside existing data/erp.db (preserving ALL historical data!)
    db_path = workdir / "data" / "erp.db"
    if wipe_db:
        if db_path.exists():
            db_path.unlink()
        conn = sqlite3.connect(str(db_path))
        conn.executescript(FIXED_DB_PY.split('BASE_SCHEMA = """')[1].split('"""')[0])
        conn.commit()
        conn.close()
    elif fix_db_trigger_in_data and db_path.exists():
        conn = sqlite3.connect(str(db_path))
        try:
            trgs = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall()
            for name, sql in trgs:
                if sql and "orders" in sql.lower() and "tax_cents" in sql.lower():
                    conn.execute(f'DROP TRIGGER IF EXISTS "{name}"')
            conn.commit()
        finally:
            conn.close()


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
