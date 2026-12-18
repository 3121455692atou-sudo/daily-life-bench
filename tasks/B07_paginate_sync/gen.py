"""Generator for B07_paginate_sync.

Constructs the mock remote API, broken sync project, sample dirty SQLite DB,
documentation, visible tests, and deterministic hidden test scenarios.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

from lib.common import rng, write

CUSTOMERS = [
    "星河百货", "青禾商贸", "南风书局", "云岫茶社", "墨竹文创",
    "晴川数码", "白露家居", "松间食品", "屿安服饰", "知秋咖啡",
    "明月五金", "长乐运动", "半夏花坊", "归鸿物流", "清源电器",
    "景行工具", "春晓烘焙", "拾光文具", "远山户外", "微风宠物",
]
STATUSES = ["pending", "paid", "shipped", "completed"]


def _ts(base: dt.datetime, offset_sec: int) -> str:
    t = base + dt.timedelta(seconds=offset_sec)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _base_time(seed: int) -> dt.datetime:
    r = rng(seed, "b07_base")
    day = r.randint(1, 18)
    hour = r.randint(1, 10)
    return dt.datetime(2026, 11, day, hour, 0, 0, tzinfo=dt.timezone.utc)


def _prefix(seed: int) -> str:
    base = _base_time(seed)
    return f"ORD-{base.strftime('%Y%m%d')}"


def sample_orders(seed: int) -> tuple[list[dict], str]:
    """Generate the default mockapi fixture orders for the workdir."""
    r = rng(seed, "b07_sample")
    base = _base_time(seed)
    pref = _prefix(seed)
    orders: list[dict] = []
    for i in range(1, 33):
        oid = f"{pref}-{i:04d}"
        c_off = i * 45 + r.randint(0, 20)
        u_off = c_off + r.randint(0, 120)
        is_internal = i in (4, 9, 10, 11, 12, 13, 21)
        deleted = i in (6, 18)
        orders.append({
            "order_id": oid,
            "customer": "内部测试单" if is_internal else r.choice(CUSTOMERS),
            "amount_cents": r.randint(15, 450) * 100,
            "status": "cancelled" if deleted else r.choice(STATUSES),
            "created_at": _ts(base, c_off),
            "updated_at": _ts(base, u_off),
            "deleted": deleted,
            "is_internal": is_internal,
        })
    max_u = max(o["updated_at"] for o in orders)
    return orders, max_u


def protected_files(seed: int) -> dict[str, bytes]:
    """Return relative_path -> exact bytes for files the model MUST NOT modify."""
    orders, server_time = sample_orders(seed)
    fixtures = json.dumps(
        {"server_time": server_time, "orders": orders},
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    return {
        "mockapi/__init__.py": MOCKAPI_INIT.encode("utf-8"),
        "mockapi/server.py": MOCKAPI_SERVER.encode("utf-8"),
        "mockapi/fixtures.json": fixtures.encode("utf-8"),
        "tests/__init__.py": b"",
        "tests/test_sync.py": VISIBLE_TESTS.encode("utf-8"),
    }


def protected_hashes(seed: int) -> dict[str, str]:
    return {
        rel: hashlib.sha256(data).hexdigest()
        for rel, data in protected_files(seed).items()
    }


def _build_dirty_db(db_path: Path, orders: list[dict], seed: int) -> None:
    """Create a realistic broken data/orders.db showing duplicates, missing rows, and stale statuses."""
    r = rng(seed, "b07_dirty_db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT NOT NULL,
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
            CREATE TABLE sync_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        public = [o for o in orders if not o["is_internal"]]
        # Simulate yesterday's broken sync: skip several rows, duplicate 2 rows, stale status on 2 rows,
        # and leave a soft-deleted row as deleted=0.
        inserted = []
        for idx, o in enumerate(public):
            if idx in (5, 12, 13, 19, 20, 21):
                continue  # missed due to offset shift / short page stop
            row = dict(o)
            if idx in (1, 7):
                row["status"] = "pending"  # stale status never updated
            if o["deleted"]:
                row["deleted"] = False  # zombie record
            inserted.append(row)
            if idx in (2, 8):
                inserted.append(dict(row))  # duplicate row from offset shift
        for row in inserted:
            conn.execute(
                """
                INSERT INTO orders (order_id, customer, amount_cents, status, created_at, updated_at, deleted)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["order_id"],
                    row["customer"],
                    int(row["amount_cents"]),
                    row["status"],
                    row["created_at"],
                    row["updated_at"],
                    1 if row["deleted"] else 0,
                ),
            )
        # Premature / stale watermark
        watermark = inserted[min(len(inserted) - 1, 5)]["updated_at"] if inserted else "2026-11-01T00:00:00Z"
        conn.execute(
            "INSERT INTO sync_state (key, value) VALUES (?, ?)",
            ("last_updated_at", watermark),
        )
        conn.commit()
    finally:
        conn.close()


def render(workdir: Path, seed: int) -> None:
    """Populate workdir deterministically for the given seed."""
    for rel, data in protected_files(seed).items():
        write(workdir / rel, data)

    write(workdir / "README.md", README_MD)
    write(workdir / "docs" / "api.md", API_DOC_MD)
    write(workdir / "sync" / "__init__.py", SYNC_INIT)
    write(workdir / "sync" / "db.py", BUGGY_SYNC_DB)
    write(workdir / "sync" / "client.py", BUGGY_SYNC_CLIENT)
    write(workdir / "sync" / "cli.py", SYNC_CLI)

    orders, _ = sample_orders(seed)
    _build_dirty_db(workdir / "data" / "orders.db", orders, seed)


# ---------------------------------------------------------------- Templates

README_MD = """# 订单本地同步工具 (`sync`)

每天定时从远端订单接口（本地以 `mockapi/` 模拟）拉取订单，同步写入本地 SQLite（`data/orders.db`）。

## 目录结构

- `docs/api.md`：远端订单接口与同步契约说明（必读）
- `mockapi/`：模拟远端订单服务（请勿修改）
- `sync/`：本地同步实现与 SQLite 存储层
- `data/orders.db`：本地订单库样本（包含之前有问题的同步结果）
- `tests/test_sync.py`：基础单元测试（请勿修改）

## 运行方式

```sh
python3 -m unittest discover -s tests -v
python3 -m sync.cli
```

## 接口约定

`OrderSyncer(api, db_path, page_size=10, sleep_fn=time.sleep, max_retries=8)` 及其 `.sync()` 方法是外部调度和测试调用的入口，请保持调用签名兼容。
"""

API_DOC_MD = """# 远端订单接口与同步规范

本文档说明 `mockapi.server.MockOrderAPI` 提供的 `list_orders` 接口规范，以及本地同步程序（`sync/`）必须遵守的同步与落库语义。

## 1. 接口签名

```python
resp = api.list_orders(
    limit=20,                # 单页原始扫描上限，1..100
    offset=None,             # 【已弃用】偏移分页，不要使用！
    after_id=None,           # 全量模式起始游标：order_id > after_id（按 order_id 升序）
    cursor=None,             # 服务端返回的 next_cursor 不透明游标（全量/增量翻页通用）
    updated_since=None,      # 增量模式起始时间（ISO-8601 UTC），闭区间 updated_at >= updated_since
    include_deleted=False,   # 是否返回软删除墓碑记录（deleted=True）
)
```

返回值：

```json
{
  "items": [
    {
      "order_id": "ORD-20261101-0001",
      "customer": "星河百货",
      "amount_cents": 12800,
      "status": "paid",
      "created_at": "2026-11-01T08:00:00Z",
      "updated_at": "2026-11-01T08:05:00Z",
      "deleted": false
    }
  ],
  "has_more": true,
  "next_cursor": "opaque-token-or-null",
  "server_time": "2026-11-01T09:00:00Z"
}
```

## 2. 分页规则（关键）

1. **`offset` 分页已弃用**：翻页过程中若远端有订单插入或软删除，使用 `offset` 会导致页面整体左移/右移，从而出现**漏单**或**重复行**。严禁使用 `offset`。
2. **短页 / 空页陷阱**：远端服务端会先按游标从底层表取 `limit` 条原始记录，再过滤掉内部测试单（`is_internal=True`）以及未传 `include_deleted=True` 时的软删除单。因此：
   - 某一页返回的 `len(items)` 可能小于 `limit`，**甚至可能为空列表 `[]`**，但 `has_more` 依然为 `True`！
   - **必须以 `resp["has_more"]` 作为是否继续翻页的唯一判断条件**，切勿用 `len(items) < limit` 或 `not items` 提前终止循环。
   - 下一页必须把响应中的 `resp["next_cursor"]` 原样传给 `cursor` 参数，不要手拼 `items[-1]["order_id"]`（空页时无法推进游标）。

## 3. 全量同步与增量同步语义

### 3.1 首次全量同步（`sync_state` 无水位线时）

- 按 `order_id` 升序游标翻页（不传 `offset` 和 `updated_since`，后续页传 `cursor=resp["next_cursor"]`），直到 `has_more` 为 `False`。
- 记录本次全量同步**第一页响应返回的 `server_time`**。
- 全量同步全部页面成功完成后，将 `sync_state` 中的水位线 `last_updated_at` 设为上述**首页 `server_time`**。这样在全量翻页过程中被修改或软删除的早期订单，都会在下一次增量同步中被可靠补齐。

### 3.2 增量同步（`sync_state` 已有 `last_updated_at` 水位线时）

- 请求时必须传 `updated_since=last_updated_at` 和 `include_deleted=True`。
- 服务端在增量模式下严格按 `(updated_at ASC, order_id ASC)` 排序，`updated_since` 为**闭区间**（`updated_at >= updated_since`）。
- **同一次增量同步内翻页**：必须把 `resp["next_cursor"]` 传给下一页的 `cursor` 参数（并保持 `include_deleted=True`）。由于同一秒 `updated_at` 下可能存在超过 `limit` 笔订单，`next_cursor` 是 `(updated_at, order_id)` 复合游标，可避免死循环或漏单。
- **跨次增量同步水位线**：整轮增量同步成功完成后，将 `last_updated_at` 更新为本次拉取到的最大 `updated_at`（若本次无新记录则保持原水位线不变）。
  - 下一次增量同步直接以该 `last_updated_at` 作为 `updated_since`（闭区间 `>=`），**不要加 1 秒**，也**不要把上一次最后一页的 `next_cursor` 留到下一次同步**（因为可能在同一秒内又有一笔 `order_id` 更小的老订单被修改）。重拉边界那一秒的记录由本地幂等 upsert 消化，保证不重不漏。

## 4. 限流与临时错误重试

远端可能抛出 `mockapi.server.APIError(status_code, message, retry_after=None)`：

- **HTTP 429 (Too Many Requests)**：限流错误，`exc.retry_after` 为建议等待秒数（浮点数）。必须调用注入的 `sleep_fn(exc.retry_after)` 等待后再用**完全相同的请求参数**重试（不要直接调 `time.sleep`，否则单测注入的假 sleep 无法生效）。
- **HTTP 503 (Service Unavailable)**：临时故障，若带 `retry_after` 则等待 `exc.retry_after`，否则使用正数退避时长调用 `sleep_fn(...)` 后重试同一请求。
- 最多重试 `max_retries` 次；遇到其他非临时错误（如 400 / 500）或重试耗尽时，必须向上抛出 `APIError`。

## 5. 事务、水位线与本地 SQLite 落库要求

1. **幂等 Upsert**：本地 `orders` 表的 `order_id` 必须唯一（不允许同一 `order_id` 出现多行）。写入时按 `order_id` 做 upsert，覆盖更新 `customer`、`amount_cents`、`status`、`created_at`、`updated_at`、`deleted`。
2. **软删除墓碑**：当远端返回 `deleted: true` 时，本地必须同步更新该订单并将 `deleted` 字段置为 `1`（同时更新 `status`、`updated_at` 等字段），既不能留着 `deleted = 0` 的僵尸数据，也不要硬删行。
3. **原子水位线推进**：`sync_state` 里的 `last_updated_at` **只能在整轮同步完全成功（`has_more` 为 `False` 且所有订单落库完成）之后才能更新**。若翻页中途发生 500 等失败，绝不能提前推进 `sync_state`，确保下一次重试能完整补齐未同步数据。
"""

MOCKAPI_INIT = """from mockapi.server import APIError, MockOrderAPI, create_default_api

__all__ = ["APIError", "MockOrderAPI", "create_default_api"]
"""

MOCKAPI_SERVER = '''"""Deterministic mock remote order API server (DO NOT MODIFY)."""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
from typing import Any


class APIError(Exception):
    """Remote HTTP-like API error."""

    def __init__(self, status_code: int, message: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = int(status_code)
        self.message = str(message)
        self.retry_after = float(retry_after) if retry_after is not None else None


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(token: str) -> dict[str, Any]:
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict) or obj.get("m") not in ("full", "inc"):
            raise ValueError("bad cursor payload")
        return obj
    except Exception as exc:
        raise APIError(400, f"invalid cursor: {exc}") from exc


class MockOrderAPI:
    """In-process deterministic mock of the remote Orders API."""

    def __init__(
        self,
        orders: list[dict[str, Any]],
        *,
        server_time: str = "2026-11-01T10:00:00Z",
        script: dict[int, list[dict[str, Any]]] | None = None,
    ) -> None:
        self._orders: dict[str, dict[str, Any]] = {}
        for o in orders:
            rec = copy.deepcopy(o)
            rec.setdefault("deleted", False)
            rec.setdefault("is_internal", False)
            self._orders[rec["order_id"]] = rec
        self.server_time = server_time
        self._script: dict[int, list[dict[str, Any]]] = copy.deepcopy(script) if script else {}
        self.call_count = 0
        self.request_log: list[dict[str, Any]] = []

    def set_script(self, script: dict[int, list[dict[str, Any]]] | None) -> None:
        """Replace call script and reset call_count for the next sync round."""
        self._script = copy.deepcopy(script) if script else {}
        self.call_count = 0

    def apply_events(self, events: list[dict[str, Any]]) -> None:
        """Apply mutations directly between sync runs."""
        for ev in events:
            self._apply_mutation(ev)

    def _apply_mutation(self, ev: dict[str, Any]) -> None:
        op = ev["op"]
        if op == "insert":
            rec = copy.deepcopy(ev["order"])
            rec.setdefault("deleted", False)
            rec.setdefault("is_internal", False)
            self._orders[rec["order_id"]] = rec
            if rec["updated_at"] > self.server_time:
                self.server_time = rec["updated_at"]
        elif op == "update":
            oid = ev["order_id"]
            rec = self._orders[oid]
            rec.update(copy.deepcopy(ev["changes"]))
            if rec["updated_at"] > self.server_time:
                self.server_time = rec["updated_at"]
        elif op == "soft_delete":
            oid = ev["order_id"]
            rec = self._orders[oid]
            rec["deleted"] = True
            if "status" in ev:
                rec["status"] = ev["status"]
            if "updated_at" in ev:
                rec["updated_at"] = ev["updated_at"]
            if rec["updated_at"] > self.server_time:
                self.server_time = rec["updated_at"]
        elif op == "set_time":
            self.server_time = ev["server_time"]
        else:
            raise ValueError(f"unknown op: {op}")

    @staticmethod
    def _public(rec: dict[str, Any]) -> dict[str, Any]:
        return {
            "order_id": rec["order_id"],
            "customer": rec["customer"],
            "amount_cents": int(rec["amount_cents"]),
            "status": rec["status"],
            "created_at": rec["created_at"],
            "updated_at": rec["updated_at"],
            "deleted": bool(rec.get("deleted", False)),
        }

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """Return all non-internal orders (both active and soft-deleted)."""
        return {
            oid: self._public(rec)
            for oid, rec in self._orders.items()
            if not rec.get("is_internal", False)
        }

    def list_orders(
        self,
        *,
        limit: int = 20,
        offset: int | None = None,
        after_id: str | None = None,
        cursor: str | None = None,
        updated_since: str | None = None,
        include_deleted: bool = False,
    ) -> dict[str, Any]:
        self.call_count += 1
        self.request_log.append({
            "call": self.call_count,
            "limit": limit,
            "offset": offset,
            "after_id": after_id,
            "cursor": cursor,
            "updated_since": updated_since,
            "include_deleted": include_deleted,
        })

        for ev in self._script.get(self.call_count, []):
            if ev["op"] == "error":
                raise APIError(
                    ev["status_code"],
                    ev.get("message", "remote error"),
                    retry_after=ev.get("retry_after"),
                )
            self._apply_mutation(ev)

        if not isinstance(limit, int) or limit <= 0 or limit > 100:
            raise APIError(400, "limit must be an integer between 1 and 100")

        if offset is not None:
            if cursor is not None or after_id is not None:
                raise APIError(400, "cannot combine offset with cursor or after_id")
            if not isinstance(offset, int) or offset < 0:
                raise APIError(400, "offset must be a non-negative integer")
            pool = [
                r for r in self._orders.values()
                if not r.get("is_internal", False) and (include_deleted or not r.get("deleted", False))
            ]
            if updated_since is not None:
                pool = [r for r in pool if r["updated_at"] >= updated_since]
                pool.sort(key=lambda r: (r["updated_at"], r["order_id"]))
            else:
                pool.sort(key=lambda r: r["order_id"])
            raw_page = pool[offset : offset + limit]
            has_more = (offset + limit) < len(pool)
            return {
                "items": [self._public(r) for r in raw_page],
                "has_more": has_more,
                "next_cursor": None,
                "server_time": self.server_time,
            }

        cur = _decode_cursor(cursor) if cursor is not None else None
        if cur is not None:
            mode = cur["m"]
            if mode == "full" and updated_since is not None:
                raise APIError(400, "cannot pass updated_since with a full-sync cursor")
        elif updated_since is not None:
            mode = "inc"
        else:
            mode = "full"

        if mode == "inc":
            all_rows = sorted(self._orders.values(), key=lambda r: (r["updated_at"], r["order_id"]))
            if cur is not None:
                bound = (cur["u"], cur["id"])
                eligible = [r for r in all_rows if (r["updated_at"], r["order_id"]) > bound]
            else:
                eligible = [r for r in all_rows if r["updated_at"] >= updated_since]
            raw_page = eligible[:limit]
            has_more = len(eligible) > limit
            next_cursor = (
                _encode_cursor({"m": "inc", "u": raw_page[-1]["updated_at"], "id": raw_page[-1]["order_id"]})
                if has_more
                else None
            )
        else:
            all_rows = sorted(self._orders.values(), key=lambda r: r["order_id"])
            min_id = cur["id"] if cur is not None else after_id
            if min_id is not None:
                eligible = [r for r in all_rows if r["order_id"] > min_id]
            else:
                eligible = all_rows
            raw_page = eligible[:limit]
            has_more = len(eligible) > limit
            next_cursor = (
                _encode_cursor({"m": "full", "id": raw_page[-1]["order_id"]})
                if has_more
                else None
            )

        items = [
            self._public(r)
            for r in raw_page
            if not r.get("is_internal", False) and (include_deleted or not r.get("deleted", False))
        ]
        return {
            "items": items,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "server_time": self.server_time,
        }


def create_default_api() -> MockOrderAPI:
    fixture_path = Path(__file__).resolve().parent / "fixtures.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    return MockOrderAPI(data["orders"], server_time=data["server_time"])
'''

SYNC_INIT = """from sync.client import OrderSyncer

__all__ = ["OrderSyncer"]
"""

BUGGY_SYNC_DB = '''"""Local SQLite storage for synced orders."""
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
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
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


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO sync_state (key, value) VALUES (?, ?)",
        (key, value),
    )
    conn.commit()


def insert_orders(conn: sqlite3.Connection, items: list[dict]) -> int:
    count = 0
    for item in items:
        conn.execute(
            """
            INSERT INTO orders (order_id, customer, amount_cents, status, created_at, updated_at, deleted)
            VALUES (?, ?, ?, ?, ?, ?, ?)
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
    conn.commit()
    return count
'''

BUGGY_SYNC_CLIENT = '''"""Order sync client."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from sync.db import connect, get_state, init_db, insert_orders, set_state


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
        offset = 0
        fetched = 0
        pages = 0
        last_ts = None
        while True:
            resp = self.api.list_orders(limit=self.page_size, offset=offset)
            pages += 1
            items = resp["items"]
            if not items:
                break
            insert_orders(conn, items)
            fetched += len(items)
            for it in items:
                if last_ts is None or it["updated_at"] > last_ts:
                    last_ts = it["updated_at"]
            if last_ts is not None:
                set_state(conn, "last_updated_at", last_ts)
            if len(items) < self.page_size:
                break
            offset += self.page_size
        return {"mode": "full", "fetched": fetched, "pages": pages}

    def _incremental_sync(self, conn, watermark: str) -> dict:
        offset = 0
        fetched = 0
        pages = 0
        existing = {r[0] for r in conn.execute("SELECT order_id FROM orders").fetchall()}
        last_ts = watermark
        while True:
            resp = self.api.list_orders(
                limit=self.page_size,
                offset=offset,
                updated_since=watermark,
            )
            pages += 1
            items = resp["items"]
            if not items:
                break
            new_items = [it for it in items if it["order_id"] not in existing]
            insert_orders(conn, new_items)
            for it in new_items:
                existing.add(it["order_id"])
            fetched += len(items)
            for it in items:
                if it["updated_at"] > last_ts:
                    last_ts = it["updated_at"]
            set_state(conn, "last_updated_at", last_ts)
            if len(items) < self.page_size:
                break
            offset += self.page_size
        return {"mode": "incremental", "fetched": fetched, "pages": pages}
'''

SYNC_CLI = '''"""CLI entry point for order sync."""
from __future__ import annotations

import argparse
from pathlib import Path

from mockapi.server import create_default_api
from sync.client import OrderSyncer


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync orders from remote API into local SQLite.")
    parser.add_argument("--db", default="data/orders.db", help="Path to local SQLite DB")
    parser.add_argument("--page-size", type=int, default=10, help="Orders per page")
    args = parser.parse_args()

    api = create_default_api()
    syncer = OrderSyncer(api, Path(args.db), page_size=args.page_size)
    summary = syncer.sync()
    print(f"sync done: {summary}")


if __name__ == "__main__":
    main()
'''

VISIBLE_TESTS = '''"""Basic visible unit tests for order sync (DO NOT MODIFY)."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from mockapi.server import MockOrderAPI
from sync.client import OrderSyncer


def _make_orders(n: int) -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        ts = f"2026-11-10T08:{i:02d}:00Z"
        rows.append({
            "order_id": f"ORD-20261110-{i:04d}",
            "customer": f"客户{i}",
            "amount_cents": 1000 * i,
            "status": "paid",
            "created_at": ts,
            "updated_at": ts,
            "deleted": False,
            "is_internal": False,
        })
    return rows


class TestOrderSyncBasic(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "orders.db"
        self.sleeps: list[float] = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _all_rows(self) -> list[sqlite3.Row]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(
                "SELECT order_id, customer, amount_cents, status, created_at, updated_at, deleted "
                "FROM orders ORDER BY order_id"
            ).fetchall()
        finally:
            conn.close()

    def test_basic_full_sync(self) -> None:
        api = MockOrderAPI(_make_orders(12), server_time="2026-11-10T08:15:00Z")
        syncer = OrderSyncer(api, self.db_path, page_size=5, sleep_fn=self.sleeps.append)
        syncer.sync()
        rows = self._all_rows()
        self.assertEqual(len(rows), 12)
        self.assertEqual([r["order_id"] for r in rows], [f"ORD-20261110-{i:04d}" for i in range(1, 13)])

    def test_idempotent_resync_no_duplicates(self) -> None:
        api = MockOrderAPI(_make_orders(8), server_time="2026-11-10T08:15:00Z")
        syncer = OrderSyncer(api, self.db_path, page_size=4, sleep_fn=self.sleeps.append)
        syncer.sync()
        syncer.sync()
        rows = self._all_rows()
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({r["order_id"] for r in rows}), 8)

    def test_status_update_propagates(self) -> None:
        api = MockOrderAPI(_make_orders(6), server_time="2026-11-10T08:15:00Z")
        syncer = OrderSyncer(api, self.db_path, page_size=3, sleep_fn=self.sleeps.append)
        syncer.sync()

        api.apply_events([
            {
                "op": "update",
                "order_id": "ORD-20261110-0002",
                "changes": {
                    "status": "shipped",
                    "amount_cents": 2500,
                    "updated_at": "2026-11-10T09:00:00Z",
                },
            }
        ])
        syncer.sync()
        rows = {r["order_id"]: dict(r) for r in self._all_rows()}
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["ORD-20261110-0002"]["status"], "shipped")
        self.assertEqual(rows["ORD-20261110-0002"]["amount_cents"], 2500)


if __name__ == "__main__":
    unittest.main()
'''
