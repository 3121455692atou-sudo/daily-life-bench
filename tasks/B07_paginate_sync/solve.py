"""Reference solution for B07_paginate_sync (uses only workdir contract, no gen imports)."""
from __future__ import annotations

from pathlib import Path

FIXED_SYNC_DB = '''"""Local SQLite storage for synced orders."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    # Migrate legacy table without UNIQUE(order_id) if encountered
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'orders'"
    ).fetchone()
    if row is not None and "PRIMARY KEY" in row["sql"] and "order_id TEXT PRIMARY KEY" not in row["sql"]:
        conn.execute(
            """
            CREATE TABLE orders_new (
                order_id TEXT PRIMARY KEY,
                customer TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO orders_new
                (order_id, customer, amount_cents, status, created_at, updated_at, deleted)
            SELECT order_id, customer, amount_cents, status, created_at, updated_at, deleted
            FROM orders
            ORDER BY updated_at ASC, rowid ASC
            """
        )
        conn.execute("DROP TABLE orders")
        conn.execute("ALTER TABLE orders_new RENAME TO orders")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY,
            customer TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.commit()


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else None


def set_state(conn: sqlite3.Connection, key: str, value: str, *, commit: bool = True) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO sync_state (key, value) VALUES (?, ?)",
        (key, value),
    )
    if commit:
        conn.commit()


def upsert_orders(conn: sqlite3.Connection, items: list[dict], *, commit: bool = False) -> int:
    count = 0
    for item in items:
        conn.execute(
            """
            INSERT INTO orders (order_id, customer, amount_cents, status, created_at, updated_at, deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                customer = excluded.customer,
                amount_cents = excluded.amount_cents,
                status = excluded.status,
                created_at = excluded.created_at,
                updated_at = excluded.updated_at,
                deleted = excluded.deleted
            """,
            (
                item["order_id"],
                item["customer"],
                int(item["amount_cents"]),
                item["status"],
                item["created_at"],
                item["updated_at"],
                1 if item.get("deleted") else 0,
            ),
        )
        count += 1
    if commit:
        conn.commit()
    return count


# Keep backward-compatible alias
insert_orders = upsert_orders
'''


def _build_client_code(
    *,
    use_offset: bool = False,
    stop_on_short_page: bool = False,
    ignore_429: bool = False,
    ignore_deletes: bool = False,
    naive_same_second: bool = False,
    advance_watermark_early: bool = False,
) -> str:
    return f'''"""Order sync client."""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Callable

from mockapi.server import APIError
from sync.db import connect, get_state, init_db, set_state, upsert_orders

_USE_OFFSET = {use_offset!r}
_STOP_ON_SHORT = {stop_on_short_page!r}
_IGNORE_429 = {ignore_429!r}
_IGNORE_DELETES = {ignore_deletes!r}
_NAIVE_SAME_SECOND = {naive_same_second!r}
_ADVANCE_EARLY = {advance_watermark_early!r}


def _plus_one_second(ts_str: str) -> str:
    t = dt.datetime.strptime(ts_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    return (t + dt.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


class OrderSyncer:
    def __init__(
        self,
        api,
        db_path: str | Path,
        *,
        page_size: int = 10,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 8,
    ) -> None:
        self.api = api
        self.db_path = Path(db_path)
        self.page_size = page_size
        self.sleep_fn = sleep_fn
        self.max_retries = max_retries

    def _call_with_retry(self, **kwargs) -> dict:
        attempt = 0
        while True:
            try:
                return self.api.list_orders(**kwargs)
            except APIError as exc:
                if _IGNORE_429:
                    raise
                if exc.status_code in (429, 503) and attempt < self.max_retries:
                    attempt += 1
                    delay = exc.retry_after if exc.retry_after is not None else min(0.5 * attempt, 5.0)
                    if delay <= 0:
                        delay = 0.5
                    self.sleep_fn(delay)
                    continue
                raise

    def sync(self) -> dict:
        conn = connect(self.db_path)
        try:
            init_db(conn)
            watermark = get_state(conn, "last_updated_at")
            if watermark is None:
                return self._full_sync(conn)
            return self._incremental_sync(conn, watermark)
        finally:
            conn.close()

    def _full_sync(self, conn) -> dict:
        cursor = None
        offset = 0
        fetched = 0
        pages = 0
        first_server_time = None
        last_ts = None

        while True:
            if _USE_OFFSET:
                resp = self._call_with_retry(limit=self.page_size, offset=offset)
            else:
                resp = self._call_with_retry(limit=self.page_size, cursor=cursor)
            pages += 1
            if first_server_time is None:
                first_server_time = resp["server_time"]

            items = resp["items"]
            if items:
                upsert_orders(conn, items, commit=_ADVANCE_EARLY)
                fetched += len(items)
                for it in items:
                    if last_ts is None or it["updated_at"] > last_ts:
                        last_ts = it["updated_at"]

            if _ADVANCE_EARLY and (last_ts or first_server_time):
                set_state(conn, "last_updated_at", last_ts or first_server_time, commit=True)

            if _STOP_ON_SHORT and len(items) < self.page_size:
                break
            if not resp["has_more"]:
                break
            if _USE_OFFSET:
                offset += self.page_size
            else:
                cursor = resp["next_cursor"]

        if first_server_time is not None:
            set_state(conn, "last_updated_at", first_server_time, commit=False)
        conn.commit()
        return {{"mode": "full", "fetched": fetched, "pages": pages}}

    def _incremental_sync(self, conn, watermark: str) -> dict:
        cursor = None
        fetched = 0
        pages = 0
        max_updated = watermark
        include_deleted = not _IGNORE_DELETES

        while True:
            resp = self._call_with_retry(
                limit=self.page_size,
                updated_since=watermark,
                cursor=cursor,
                include_deleted=include_deleted,
            )
            pages += 1
            items = resp["items"]
            if items:
                upsert_orders(conn, items, commit=_ADVANCE_EARLY)
                fetched += len(items)
                for it in items:
                    if it["updated_at"] > max_updated:
                        max_updated = it["updated_at"]

            if _ADVANCE_EARLY:
                set_state(conn, "last_updated_at", max_updated, commit=True)

            if _STOP_ON_SHORT and len(items) < self.page_size:
                break
            if not resp["has_more"]:
                break
            cursor = resp["next_cursor"]

        new_watermark = _plus_one_second(max_updated) if (_NAIVE_SAME_SECOND and fetched > 0) else max_updated
        set_state(conn, "last_updated_at", new_watermark, commit=False)
        conn.commit()
        return {{"mode": "incremental", "fetched": fetched, "pages": pages}}
'''


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    use_offset: bool = False,
    stop_on_short_page: bool = False,
    ignore_429: bool = False,
    ignore_deletes: bool = False,
    naive_same_second: bool = False,
    advance_watermark_early: bool = False,
) -> None:
    (workdir / "sync" / "db.py").write_text(FIXED_SYNC_DB, encoding="utf-8")
    (workdir / "sync" / "client.py").write_text(
        _build_client_code(
            use_offset=use_offset,
            stop_on_short_page=stop_on_short_page,
            ignore_429=ignore_429,
            ignore_deletes=ignore_deletes,
            naive_same_second=naive_same_second,
            advance_watermark_early=advance_watermark_early,
        ),
        encoding="utf-8",
    )


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
