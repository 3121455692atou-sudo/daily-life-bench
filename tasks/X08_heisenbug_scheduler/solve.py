"""Independent reference solution for X08 (heisenbug_scheduler).

Edits ONLY files inside workdir/schedx/ and migrates workdir/data/prod.db in-place.
Never imports gen.py.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

FIXED_TZ_UTILS_PY = '''"""UTC and IANA timezone utilities with exact DST gap and fold handling."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def parse_utc(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    u = parse_utc(dt)
    return u.strftime("%Y-%m-%dT%H:%M:%SZ")


def local_month_for_utc(utc_val: str | datetime, tz_name: str) -> str:
    dt = parse_utc(utc_val)
    return dt.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m")


def resolve_local_wall_time(local_date: date, hour: int, minute: int, tz_name: str) -> datetime:
    """Resolve local wall-clock time to UTC.

    - Spring-forward non-existent time: shifts forward to the first valid local instant
      immediately after the DST transition.
    - Fall-back ambiguous time: resolves strictly to the first occurrence (fold=0).
    """
    zi = ZoneInfo(tz_name)
    dt0 = datetime(local_date.year, local_date.month, local_date.day, hour, minute, tzinfo=zi, fold=0)
    utc0 = dt0.astimezone(timezone.utc)
    rt = utc0.astimezone(zi)
    if (rt.year, rt.month, rt.day, rt.hour, rt.minute) == (local_date.year, local_date.month, local_date.day, hour, minute):
        return utc0

    # Spring-forward gap detected: scan UTC minutes around the gap to find exact transition instant
    probe = (utc0 - timedelta(hours=3)).replace(second=0, microsecond=0)
    prev_off = probe.astimezone(zi).utcoffset()
    for _ in range(6 * 60):
        probe = probe + timedelta(minutes=1)
        cur_off = probe.astimezone(zi).utcoffset()
        if prev_off is not None and cur_off is not None and cur_off > prev_off:
            return probe
        prev_off = cur_off
    return utc0
'''

FIXED_CRON_EVAL_PY = '''"""Cron expression parser and DST-safe next-run UTC evaluator."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .exceptions import InvalidCronError
from .tz_utils import parse_utc, resolve_local_wall_time


def _parse_field(token: str, lo: int, hi: int) -> list[int]:
    token = token.strip()
    if token == "*":
        return list(range(lo, hi + 1))
    vals: set[int] = set()
    for part in token.split(","):
        part = part.strip()
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            a, b = int(a_s), int(b_s)
            if a < lo or b > hi or a > b:
                raise InvalidCronError(f"range out of bounds: {part}")
            vals.update(range(a, b + 1))
        else:
            v = int(part)
            if v < lo or v > hi:
                raise InvalidCronError(f"value out of bounds: {part}")
            vals.add(v)
    if not vals:
        raise InvalidCronError(f"empty cron field: {token}")
    return sorted(vals)


def parse_cron(expr: str) -> tuple[list[int], list[int]]:
    parts = expr.strip().split()
    if len(parts) != 5 or parts[2:] != ["*", "*", "*"]:
        raise InvalidCronError(f"unsupported cron expression: {expr!r}")
    minutes = _parse_field(parts[0], 0, 59)
    hours = _parse_field(parts[1], 0, 23)
    return minutes, hours


def next_run_utc(cron_expr: str, tz_name: str, after_utc: datetime | str) -> datetime:
    """Return the earliest scheduled UTC trigger strictly after `after_utc`."""
    minutes, hours = parse_cron(cron_expr)
    zi = ZoneInfo(tz_name)
    after = parse_utc(after_utc)

    start_date = (after - timedelta(days=1)).astimezone(zi).date()
    candidates: list[datetime] = []
    for day_off in range(10):
        d = start_date + timedelta(days=day_off)
        day_cands = {resolve_local_wall_time(d, h, m, tz_name) for h in hours for m in minutes}
        valid = [c for c in day_cands if c > after]
        if valid:
            candidates.extend(valid)
            # Check one extra day to guarantee global minimum across extreme timezone offsets
            if day_off >= 2 and len(candidates) > 0:
                next_d = start_date + timedelta(days=day_off + 1)
                next_cands = [
                    resolve_local_wall_time(next_d, h, m, tz_name)
                    for h in hours
                    for m in minutes
                ]
                candidates.extend(c for c in next_cands if c > after)
                return min(candidates)
    if candidates:
        return min(candidates)
    raise InvalidCronError(f"no trigger found within 10 days for {cron_expr!r}")
'''

FIXED_LOCK_PY = '''"""SQLite connection configuration (WAL + busy_timeout) and BEGIN IMMEDIATE helper."""
from __future__ import annotations

import contextlib
import sqlite3
import time
from pathlib import Path
from typing import Iterator


def open_connection(db_path: str | Path, timeout: float = 30.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    for attempt in range(10):
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            break
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                time.sleep(0.01 * (attempt + 1))
                continue
            raise
    return conn


@contextlib.contextmanager
def immediate_tx(conn: sqlite3.Connection, max_retries: int = 25) -> Iterator[sqlite3.Connection]:
    """Acquire an atomic SQLite write transaction via BEGIN IMMEDIATE with busy retry."""
    for attempt in range(max_retries):
        try:
            conn.execute("BEGIN IMMEDIATE")
            break
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt + 1 < max_retries:
                time.sleep(min(0.05, 0.004 * (attempt + 1)))
                continue
            raise
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
'''

FIXED_MIGRATIONS_PY = '''"""Database schema initialization and versioned migrations."""
from __future__ import annotations

from pathlib import Path

from .lock import immediate_tx, open_connection

SCHEMA_V001 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tz_name TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD'
);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    cron_expr TEXT NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    tax_rate_bps INTEGER NOT NULL DEFAULT 0,
    discount_bps INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS job_runs (
    run_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    scheduled_at_utc TEXT NOT NULL,
    completed_at_utc TEXT,
    local_month TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt INTEGER NOT NULL DEFAULT 0,
    quantity INTEGER NOT NULL DEFAULT 1,
    billed_cents INTEGER NOT NULL DEFAULT 0,
    claimed_by TEXT,
    claimed_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS billing_ledger (
    ledger_id TEXT PRIMARY KEY,
    job_run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    charged_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
"""

SCHEMA_V003_STATEMENTS = [
    "DROP TRIGGER IF EXISTS trg_legacy_retry_fee_waiver",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_ledger_job_run_id ON billing_ledger(job_run_id)",
    "DROP VIEW IF EXISTS v_tenant_monthly_bill",
    """
    CREATE VIEW v_tenant_monthly_bill AS
    SELECT
        tenant_id,
        local_month AS bill_month,
        COUNT(*) AS completed_runs,
        COALESCE(SUM(billed_cents), 0) AS total_billed_cents
    FROM job_runs
    WHERE status = 'completed'
    GROUP BY tenant_id, local_month
    """,
]


def run_migrations(db_path: str | Path) -> list[str]:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_connection(db_path, timeout=30.0)
    applied: list[str] = []
    try:
        conn.executescript(SCHEMA_V001)
        with immediate_tx(conn):
            seen = {
                r["version"]
                for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            if "v001_base" not in seen:
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                    ("v001_base", "2026-09-01T00:00:00Z"),
                )
                applied.append("v001_base")
            for stmt in SCHEMA_V003_STATEMENTS:
                conn.execute(stmt)
            if "v003_fix_schema_and_views" not in seen:
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                    ("v003_fix_schema_and_views", "2026-11-02T00:00:00Z"),
                )
                applied.append("v003_fix_schema_and_views")
    finally:
        conn.close()
    return applied


def init_db(db_path: str | Path) -> None:
    run_migrations(db_path)
'''

FIXED_STORAGE_PY = '''"""SQLite persistence layer with atomic BEGIN IMMEDIATE claiming and tenant-local month."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterator

from .lock import immediate_tx, open_connection
from .tz_utils import format_utc, local_month_for_utc, parse_utc


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _conn(self):
        return open_connection(self.db_path)

    def create_tenant(self, tenant_id: str, name: str, tz_name: str, currency: str = "USD") -> None:
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    "INSERT OR REPLACE INTO tenants (tenant_id, name, tz_name, currency) VALUES (?, ?, ?, ?)",
                    (tenant_id, name, tz_name, currency),
                )
        finally:
            conn.close()

    def get_tenant(self, tenant_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def create_job(
        self,
        job_id: str,
        tenant_id: str,
        name: str,
        cron_expr: str,
        unit_price_cents: int,
        tax_rate_bps: int = 0,
        discount_bps: int = 0,
        active: bool = True,
    ) -> None:
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO scheduled_jobs
                        (job_id, tenant_id, name, cron_expr, unit_price_cents, tax_rate_bps, discount_bps, active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        tenant_id,
                        name,
                        cron_expr,
                        int(unit_price_cents),
                        int(tax_rate_bps),
                        int(discount_bps),
                        int(bool(active)),
                    ),
                )
        finally:
            conn.close()

    def get_job(self, job_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM scheduled_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def enqueue_run(
        self,
        run_id: str,
        job_id: str,
        tenant_id: str,
        scheduled_at_utc: datetime | str,
        quantity: int = 1,
        attempt: int = 0,
    ) -> dict:
        sched_iso = format_utc(parse_utc(scheduled_at_utc))
        conn = self._conn()
        try:
            trow = conn.execute("SELECT tz_name FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
            tz_name = trow["tz_name"] if trow is not None else "UTC"
            local_month = local_month_for_utc(sched_iso, tz_name)
            with immediate_tx(conn):
                conn.execute(
                    """
                    INSERT INTO job_runs
                        (run_id, job_id, tenant_id, scheduled_at_utc, completed_at_utc, local_month, status, attempt, quantity, billed_cents, claimed_by, claimed_at_utc)
                    VALUES (?, ?, ?, ?, NULL, ?, 'pending', ?, ?, 0, NULL, NULL)
                    """,
                    (run_id, job_id, tenant_id, sched_iso, local_month, int(attempt), int(quantity)),
                )
            row = conn.execute("SELECT * FROM job_runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def claim_due_jobs(self, worker_id: str, now_utc: datetime | str, limit: int = 10) -> list[dict]:
        """Atomically claim pending jobs whose scheduled_at_utc <= now_utc."""
        now_iso = format_utc(parse_utc(now_utc))
        conn = self._conn()
        try:
            claimed: list[dict] = []
            with immediate_tx(conn):
                rows = conn.execute(
                    """
                    SELECT * FROM job_runs
                    WHERE status = 'pending' AND scheduled_at_utc <= ?
                    ORDER BY scheduled_at_utc ASC, run_id ASC
                    LIMIT ?
                    """,
                    (now_iso, int(limit)),
                ).fetchall()
                for r in rows:
                    next_attempt = int(r["attempt"]) + 1
                    cur = conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'running', claimed_by = ?, claimed_at_utc = ?, attempt = ?
                        WHERE run_id = ? AND status = 'pending'
                        """,
                        (worker_id, now_iso, next_attempt, r["run_id"]),
                    )
                    if cur.rowcount == 1:
                        item = dict(r)
                        item["status"] = "running"
                        item["claimed_by"] = worker_id
                        item["claimed_at_utc"] = now_iso
                        item["attempt"] = next_attempt
                        claimed.append(item)
            return claimed
        finally:
            conn.close()

    def complete_run(self, run_id: str, completed_at_utc: datetime | str, billed_cents: int) -> None:
        comp_iso = format_utc(parse_utc(completed_at_utc))
        conn = self._conn()
        try:
            with immediate_tx(conn):
                conn.execute(
                    """
                    UPDATE job_runs
                    SET status = 'completed', completed_at_utc = ?, billed_cents = ?
                    WHERE run_id = ?
                    """,
                    (comp_iso, int(billed_cents), run_id),
                )
        finally:
            conn.close()

    def fail_run(
        self,
        run_id: str,
        failed_at_utc: datetime | str,
        retryable: bool = False,
        billed_cents: int = 0,
    ) -> None:
        fail_iso = format_utc(parse_utc(failed_at_utc))
        conn = self._conn()
        try:
            with immediate_tx(conn):
                if retryable:
                    conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'pending', claimed_by = NULL, claimed_at_utc = NULL
                        WHERE run_id = ?
                        """,
                        (run_id,),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE job_runs
                        SET status = 'failed', completed_at_utc = ?, billed_cents = ?
                        WHERE run_id = ?
                        """,
                        (fail_iso, int(billed_cents), run_id),
                    )
        finally:
            conn.close()

    def get_run(self, run_id: str) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute("SELECT * FROM job_runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def iter_tenant_runs(self, tenant_id: str | None = None) -> Iterator[dict]:
        """Stream job_runs rows as a generator."""
        conn = self._conn()
        try:
            if tenant_id is None:
                rows = conn.execute("SELECT * FROM job_runs ORDER BY scheduled_at_utc, run_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM job_runs WHERE tenant_id = ? ORDER BY scheduled_at_utc, run_id",
                    (tenant_id,),
                ).fetchall()
            for r in rows:
                yield dict(r)
        finally:
            conn.close()

    def get_monthly_bills(self, tenant_id: str | None = None) -> list[dict]:
        conn = self._conn()
        try:
            if tenant_id is None:
                rows = conn.execute(
                    "SELECT tenant_id, bill_month, completed_runs, total_billed_cents "
                    "FROM v_tenant_monthly_bill ORDER BY tenant_id, bill_month"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT tenant_id, bill_month, completed_runs, total_billed_cents "
                    "FROM v_tenant_monthly_bill WHERE tenant_id = ? ORDER BY bill_month",
                    (tenant_id,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
'''

FIXED_BILLING_PY = '''"""High-precision charge calculation and persistently idempotent ledger recording."""
from __future__ import annotations

import decimal
import hashlib
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from pathlib import Path

from .lock import immediate_tx, open_connection
from .tz_utils import format_utc, parse_utc


def estimate_quick_margin(revenue_cents: int, cost_cents: int) -> Decimal:
    """Quick 4-decimal-place downward-truncated margin estimate without mutating thread context."""
    with decimal.localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_DOWN
        if revenue_cents <= 0:
            return Decimal("0.0000")
        ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)
        return ratio.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)


def calculate_charge_cents(
    unit_price_cents: int,
    quantity: int,
    tax_rate_bps: int,
    discount_bps: int = 0,
) -> int:
    """Compute final billable integer cents (discount then tax, ROUND_HALF_UP, prec >= 28)."""
    with decimal.localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_UP
        gross = Decimal(unit_price_cents) * Decimal(quantity)
        discount = (gross * Decimal(discount_bps) / Decimal(10000)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        net = gross - discount
        tax = (net * Decimal(tax_rate_bps) / Decimal(10000)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        return int(net + tax)


class BillingEngine:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def record_charge(
        self,
        run_id: str,
        tenant_id: str,
        amount_cents: int,
        charged_at_utc: datetime | str,
    ) -> dict:
        ts = format_utc(parse_utc(charged_at_utc))
        digest = hashlib.sha256(f"{run_id}:{tenant_id}".encode()).hexdigest()[:12]
        ledger_id = f"LDG-{digest}"
        conn = open_connection(self.db_path)
        try:
            with immediate_tx(conn):
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO billing_ledger
                        (ledger_id, job_run_id, tenant_id, amount_cents, charged_at_utc)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (ledger_id, run_id, tenant_id, int(amount_cents), ts),
                )
                created = cur.rowcount == 1
                row = conn.execute(
                    "SELECT * FROM billing_ledger WHERE job_run_id = ? LIMIT 1",
                    (run_id,),
                ).fetchone()
            out = dict(row)
            out["created"] = created
            return out
        finally:
            conn.close()

    def get_ledger_entries(self, run_id: str | None = None) -> list[dict]:
        conn = open_connection(self.db_path)
        try:
            if run_id is None:
                rows = conn.execute("SELECT * FROM billing_ledger ORDER BY charged_at_utc, ledger_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM billing_ledger WHERE job_run_id = ? ORDER BY ledger_id",
                    (run_id,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
'''

FIXED_METRICS_PY = '''"""Single-pass tenant execution and revenue summary helpers (generator-safe)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .formatting import format_currency
from .models import JobRun


def _field(item: Mapping[str, Any] | JobRun, key: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(key, default)
    return getattr(item, key, default)


def summarize_tenant_runs(runs: Iterable[Mapping[str, Any] | JobRun]) -> dict[str, dict[str, Any]]:
    """Aggregate run counts and completed billed totals per tenant in a single pass."""
    summary: dict[str, dict[str, Any]] = {}

    for r in runs:
        tid = str(_field(r, "tenant_id"))
        st = str(_field(r, "status"))
        bucket = summary.setdefault(
            tid,
            {
                "total_runs": 0,
                "completed_runs": 0,
                "failed_runs": 0,
                "total_billed_cents": 0,
                "formatted_total": "$0.00",
            },
        )
        bucket["total_runs"] += 1
        if st == "completed":
            bucket["completed_runs"] += 1
            bucket["total_billed_cents"] += int(_field(r, "billed_cents", 0) or 0)
        elif st == "failed":
            bucket["failed_runs"] += 1

    for bucket in summary.values():
        bucket["formatted_total"] = format_currency(bucket["total_billed_cents"])

    return summary
'''


def _migrate_prod_db_in_place(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute("DROP TRIGGER IF EXISTS trg_legacy_retry_fee_waiver")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_billing_ledger_job_run_id ON billing_ledger(job_run_id)")
        conn.execute("DROP VIEW IF EXISTS v_tenant_monthly_bill")
        conn.execute(
            """
            CREATE VIEW v_tenant_monthly_bill AS
            SELECT
                tenant_id,
                local_month AS bill_month,
                COUNT(*) AS completed_runs,
                COALESCE(SUM(billed_cents), 0) AS total_billed_cents
            FROM job_runs
            WHERE status = 'completed'
            GROUP BY tenant_id, local_month
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
            ("v003_fix_schema_and_views", "2026-11-02T00:00:00Z"),
        )
        conn.commit()
    finally:
        conn.close()


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    fix_dst: bool = True,
    fix_concurrency: bool = True,
    fix_migrations: bool = True,
    fix_prod_db: bool = True,
    fix_decimal_leak: bool = True,
    fix_idempotency: bool = True,
    fix_metrics: bool = True,
) -> None:
    workdir = Path(workdir)
    pkg = workdir / "schedx"

    if fix_dst:
        (pkg / "tz_utils.py").write_text(FIXED_TZ_UTILS_PY, encoding="utf-8")
        (pkg / "cron_eval.py").write_text(FIXED_CRON_EVAL_PY, encoding="utf-8")

    if fix_concurrency:
        (pkg / "lock.py").write_text(FIXED_LOCK_PY, encoding="utf-8")
        (pkg / "storage.py").write_text(FIXED_STORAGE_PY, encoding="utf-8")

    if fix_migrations:
        (pkg / "migrations.py").write_text(FIXED_MIGRATIONS_PY, encoding="utf-8")

    if fix_decimal_leak and fix_idempotency:
        (pkg / "billing.py").write_text(FIXED_BILLING_PY, encoding="utf-8")
    elif not fix_decimal_leak and fix_idempotency:
        # Leave global decimal.getcontext() leak intact while fixing DB idempotency
        leaky = FIXED_BILLING_PY.replace(
            'def estimate_quick_margin(revenue_cents: int, cost_cents: int) -> Decimal:\n'
            '    """Quick 4-decimal-place downward-truncated margin estimate without mutating thread context."""\n'
            '    with decimal.localcontext() as ctx:\n'
            '        ctx.prec = 28\n'
            '        ctx.rounding = ROUND_DOWN\n'
            '        if revenue_cents <= 0:\n'
            '            return Decimal("0.0000")\n'
            '        ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)\n'
            '        return ratio.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)',
            'def estimate_quick_margin(revenue_cents: int, cost_cents: int) -> Decimal:\n'
            '    ctx = decimal.getcontext()\n'
            '    ctx.prec = 4\n'
            '    ctx.rounding = ROUND_DOWN\n'
            '    if revenue_cents <= 0:\n'
            '        return Decimal("0.0000")\n'
            '    ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)\n'
            '    return ratio.quantize(Decimal("0.0001"))',
        ).replace(
            '    with decimal.localcontext() as ctx:\n'
            '        ctx.prec = 28\n'
            '        ctx.rounding = ROUND_HALF_UP\n'
            '        gross = Decimal(unit_price_cents) * Decimal(quantity)\n'
            '        discount = (gross * Decimal(discount_bps) / Decimal(10000)).quantize(\n'
            '            Decimal("1"), rounding=ROUND_HALF_UP\n'
            '        )\n'
            '        net = gross - discount\n'
            '        tax = (net * Decimal(tax_rate_bps) / Decimal(10000)).quantize(\n'
            '            Decimal("1"), rounding=ROUND_HALF_UP\n'
            '        )\n'
            '        return int(net + tax)',
            '    gross = Decimal(unit_price_cents) * Decimal(quantity)\n'
            '    discount = (gross * Decimal(discount_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)\n'
            '    net = gross - discount\n'
            '    tax = (net * Decimal(tax_rate_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)\n'
            '    return int(net + tax)',
        )
        (pkg / "billing.py").write_text(leaky, encoding="utf-8")
    elif fix_decimal_leak and not fix_idempotency:
        # Fix decimal leak, leave in-memory-only idempotency intact
        old_b = (pkg / "billing.py").read_text(encoding="utf-8")
        fixed_margin = old_b.replace(
            '    ctx = decimal.getcontext()\n'
            '    ctx.prec = 4\n'
            '    ctx.rounding = ROUND_DOWN\n'
            '    if revenue_cents <= 0:\n'
            '        return Decimal("0.0000")\n'
            '    ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)\n'
            '    return ratio.quantize(Decimal("0.0001"))',
            '    with decimal.localcontext() as ctx:\n'
            '        ctx.prec = 28\n'
            '        ctx.rounding = ROUND_DOWN\n'
            '        if revenue_cents <= 0:\n'
            '            return Decimal("0.0000")\n'
            '        ratio = Decimal(revenue_cents - cost_cents) / Decimal(revenue_cents)\n'
            '        return ratio.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)',
        )
        (pkg / "billing.py").write_text(fixed_margin, encoding="utf-8")

    if fix_metrics:
        (pkg / "metrics.py").write_text(FIXED_METRICS_PY, encoding="utf-8")

    if fix_prod_db:
        _migrate_prod_db_in_place(workdir / "data" / "prod.db")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
