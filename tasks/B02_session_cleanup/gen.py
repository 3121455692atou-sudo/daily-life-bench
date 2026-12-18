"""Generator for B02: session auth bugs + live SQLite DB migration."""
from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
from pathlib import Path

from lib.common import rng, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))

USERS = [
    (1, "lin_xiaoman", "林小满"),
    (2, "zhou_ming", "周明"),
    (3, "chen_yu", "陈雨"),
    (4, "wang_lei", "王磊"),
    (5, "zhao_qing", "赵晴"),
    (6, "sun_hao", "孙浩"),
    (7, "wu_jia", "吴佳"),
    (8, "xu_fei", "许飞"),
    (9, "he_ning", "何宁"),
    (10, "luo_wei", "罗伟"),
]


def snapshot_utc(seed: int) -> dt.datetime:
    """Deterministic maintenance snapshot time in UTC (just after Beijing midnight)."""
    return dt.datetime(2026, 12, 14, 16, 30, 0, tzinfo=UTC) + dt.timedelta(minutes=seed * 7)


def _fmt_canonical(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_legacy(t: dt.datetime, style: str) -> str:
    if style == "v1_bj_naive":
        return t.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S")
    if style == "v2_utc_space":
        return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%SZ")
    if style == "v25_iso_bj":
        return t.astimezone(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    if style == "v3_utc_iso":
        return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    raise ValueError(style)


def _make_tok(r, prefix: str, idx: int) -> str:
    raw = f"{prefix}_{idx}_{r.getrandbits(96):024x}".encode("utf-8")
    return f"sess_{hashlib.sha256(raw).hexdigest()[:32]}"


def session_specs(seed: int) -> list[dict]:
    """Constructive list of pre-existing sessions in data/app.db with exact UTC truth."""
    r = rng(seed, "b02_sessions")
    snap = snapshot_utc(seed)
    items: list[dict] = []
    seq = 0

    def add(user_id: int, device_id: str, remember_me: bool,
            created_delta: dt.timedelta, last_seen_delta: dt.timedelta,
            exp_delta: dt.timedelta, abs_delta: dt.timedelta,
            style: str, label: str) -> None:
        nonlocal seq
        seq += 1
        c = snap + created_delta
        ls = snap + last_seen_delta
        ex = snap + exp_delta
        ab = snap + abs_delta
        is_valid = (snap < ex) and (snap < ab)
        items.append({
            "token": _make_tok(r, f"s{seed}", seq),
            "user_id": user_id,
            "device_id": device_id,
            "remember_me": 1 if remember_me else 0,
            "created_utc": c,
            "last_seen_utc": ls,
            "expires_utc": ex,
            "abs_expires_utc": ab,
            "style": style,
            "valid_at_snap": is_valid,
            "label": label,
        })

    # --- VALID normal sessions (across all legacy formats; all must survive!) ---
    # User 1 has 3 concurrent valid devices in different legacy formats!
    add(1, "ios-phone-01", False, dt.timedelta(minutes=-80), dt.timedelta(minutes=-30),
        dt.timedelta(minutes=30), dt.timedelta(hours=22, minutes=40), "v1_bj_naive", "valid_v1_normal")
    add(1, "mac-chrome-02", False, dt.timedelta(minutes=-50), dt.timedelta(minutes=-10),
        dt.timedelta(minutes=65), dt.timedelta(hours=23, minutes=10), "v2_utc_space", "valid_v2_normal")
    add(1, "ipad-safari-03", False, dt.timedelta(minutes=-20), dt.timedelta(minutes=-5),
        dt.timedelta(minutes=105), dt.timedelta(hours=23, minutes=40), "v25_iso_bj", "valid_v25_normal")

    # Edge valid: expires 1 second after snapshot in v1 Beijing naive format
    add(2, "android-app-01", False, dt.timedelta(hours=-2, seconds=1), dt.timedelta(minutes=-40),
        dt.timedelta(seconds=1), dt.timedelta(hours=22), "v1_bj_naive", "valid_v1_edge_1s")
    add(3, "win-edge-01", False, dt.timedelta(minutes=-45), dt.timedelta(minutes=-15),
        dt.timedelta(minutes=75), dt.timedelta(hours=23, minutes=15), "v2_utc_space", "valid_v2_normal_2")
    add(4, "linux-ff-01", False, dt.timedelta(minutes=-15), dt.timedelta(minutes=-2),
        dt.timedelta(minutes=110), dt.timedelta(hours=23, minutes=45), "v3_utc_iso", "valid_v3_normal")

    # --- VALID remember-me sessions (including >24h old ones! All must survive!) ---
    add(2, "mac-desktop-09", True, dt.timedelta(days=-5), dt.timedelta(hours=-3),
        dt.timedelta(days=25), dt.timedelta(days=85), "v1_bj_naive", "valid_v1_remember")
    add(5, "ios-phone-05", True, dt.timedelta(days=-12), dt.timedelta(days=-1),
        dt.timedelta(days=18), dt.timedelta(days=78), "v2_utc_space", "valid_v2_remember")
    add(5, "win-chrome-05", True, dt.timedelta(days=-2), dt.timedelta(hours=-6),
        dt.timedelta(days=28), dt.timedelta(days=88), "v25_iso_bj", "valid_v25_remember")
    add(6, "android-pad-06", True, dt.timedelta(days=-40), dt.timedelta(hours=-12),
        dt.timedelta(days=20), dt.timedelta(days=50), "v1_bj_naive", "valid_v1_remember_old")
    add(7, "mac-safari-07", True, dt.timedelta(days=-8), dt.timedelta(minutes=-25),
        dt.timedelta(days=22), dt.timedelta(days=82), "v3_utc_iso", "valid_v3_remember")

    # --- EXPIRED normal sessions (subtle traps: v1 BJ date 12-15 > UTC 12-14, v25 +08:00 > Z) ---
    # Edge expired: expires EXACTLY at snapshot_utc (strict < means expired)
    add(3, "ios-old-30", False, dt.timedelta(hours=-2), dt.timedelta(hours=-1),
        dt.timedelta(seconds=0), dt.timedelta(hours=22), "v1_bj_naive", "expired_v1_exact_boundary")
    # Expired 1 second before snapshot in v1 Beijing naive (string starts with 2026-12-15 00:...)
    add(4, "android-old-40", False, dt.timedelta(hours=-3), dt.timedelta(hours=-2),
        dt.timedelta(seconds=-1), dt.timedelta(hours=21), "v1_bj_naive", "expired_v1_1s")
    # Expired 20 min before snapshot in v1 Beijing naive
    add(6, "win-old-60", False, dt.timedelta(hours=-3), dt.timedelta(hours=-2, minutes=-20),
        dt.timedelta(minutes=-20), dt.timedelta(hours=21), "v1_bj_naive", "expired_v1_20m")
    # Expired 15 min before snapshot in v2.5 +08:00 (string 2026-12-15T00:15:00+08:00 > UTC string!)
    add(7, "mac-old-70", False, dt.timedelta(hours=-2, minutes=-15), dt.timedelta(hours=-2, minutes=-15),
        dt.timedelta(minutes=-15), dt.timedelta(hours=21, minutes=45), "v25_iso_bj", "expired_v25_15m")
    # Expired 40 min before snapshot in v2 UTC space
    add(8, "ios-old-80", False, dt.timedelta(hours=-3), dt.timedelta(hours=-2, minutes=-40),
        dt.timedelta(minutes=-40), dt.timedelta(hours=21), "v2_utc_space", "expired_v2_40m")
    # Legacy un-capped refresh: expires_at is in future (+30m), BUT absolute_expires_at already passed (-10m)!
    add(8, "web-uncapped-81", False, dt.timedelta(hours=-24, minutes=-10), dt.timedelta(hours=-1, minutes=-30),
        dt.timedelta(minutes=30), dt.timedelta(minutes=-10), "v25_iso_bj", "expired_abs_ceiling")

    # --- EXPIRED remember-me sessions ---
    add(9, "ios-old-90", True, dt.timedelta(days=-35), dt.timedelta(days=-31),
        dt.timedelta(days=-1), dt.timedelta(days=55), "v1_bj_naive", "expired_v1_remember")
    add(9, "win-old-91", True, dt.timedelta(days=-92), dt.timedelta(days=-1),
        dt.timedelta(days=29), dt.timedelta(days=-2), "v2_utc_space", "expired_v2_remember_abs")
    add(10, "android-old-100", True, dt.timedelta(days=-31), dt.timedelta(days=-30, hours=-1),
        dt.timedelta(minutes=-25), dt.timedelta(days=59), "v25_iso_bj", "expired_v25_remember")

    # Extra seed-varied sessions (mix of valid & expired across users & formats)
    styles = ["v1_bj_naive", "v2_utc_space", "v25_iso_bj", "v3_utc_iso"]
    for i in range(10):
        uid = r.randint(1, len(USERS))
        dev = f"dev-{r.choice(['ios', 'android', 'mac', 'win'])}-{100 + i}"
        rem = r.random() < 0.4
        st = r.choice(styles)
        if r.random() < 0.5:
            # Valid
            if rem:
                exp_d = dt.timedelta(days=r.randint(2, 27), minutes=r.randint(1, 50))
                abs_d = exp_d + dt.timedelta(days=r.randint(5, 50))
                c_d = dt.timedelta(days=-r.randint(1, 20))
            else:
                exp_d = dt.timedelta(minutes=r.randint(5, 115))
                abs_d = dt.timedelta(hours=r.randint(4, 22))
                c_d = dt.timedelta(minutes=-r.randint(10, 90))
            add(uid, dev, rem, c_d, dt.timedelta(minutes=-r.randint(1, 30)), exp_d, abs_d, st, f"extra_valid_{i}")
        else:
            # Expired
            if rem:
                exp_d = dt.timedelta(minutes=-r.randint(5, 600))
                abs_d = dt.timedelta(days=r.randint(10, 50))
                c_d = dt.timedelta(days=-r.randint(31, 45))
            else:
                exp_d = dt.timedelta(minutes=-r.randint(2, 180))
                abs_d = dt.timedelta(hours=r.randint(5, 20))
                c_d = dt.timedelta(hours=-r.randint(3, 6))
            add(uid, dev, rem, c_d, exp_d - dt.timedelta(hours=1), exp_d, abs_d, st, f"extra_expired_{i}")

    return items


def truth(seed: int) -> dict:
    snap = snapshot_utc(seed)
    specs = session_specs(seed)
    valid = {}
    expired = {}
    for s in specs:
        entry = {
            "token": s["token"],
            "user_id": s["user_id"],
            "device_id": s["device_id"],
            "remember_me": bool(s["remember_me"]),
            "created_utc": _fmt_canonical(s["created_utc"]),
            "last_seen_utc": _fmt_canonical(s["last_seen_utc"]),
            "expires_utc": _fmt_canonical(s["expires_utc"]),
            "abs_expires_utc": _fmt_canonical(s["abs_expires_utc"]),
            "style": s["style"],
            "label": s["label"],
        }
        if s["valid_at_snap"]:
            valid[s["token"]] = entry
        else:
            expired[s["token"]] = entry
    return {
        "snapshot_utc": _fmt_canonical(snap),
        "users": [{"id": u[0], "username": u[1], "display_name": u[2]} for u in USERS],
        "valid_sessions": valid,
        "expired_sessions": expired,
    }


def protected_hashes() -> dict[str, str]:
    return {
        "tests/test_sessions.py": hashlib.sha256(TEST_SESSIONS_PY.encode("utf-8")).hexdigest(),
    }


def _create_db(db_path: Path, seed: int) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    snap = snapshot_utc(seed)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA page_size = 4096")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        conn.executemany(
            "INSERT INTO users (id, username, display_name) VALUES (?, ?, ?)",
            USERS,
        )
        conn.execute(
            "INSERT INTO system_meta (key, value) VALUES (?, ?)",
            ("snapshot_time", _fmt_canonical(snap)),
        )
        conn.execute(
            "INSERT INTO system_meta (key, value) VALUES (?, ?)",
            ("schema_version", "2.5"),
        )
        rows = []
        for s in session_specs(seed):
            st = s["style"]
            rows.append((
                s["token"],
                s["user_id"],
                s["device_id"],
                s["remember_me"],
                _fmt_legacy(s["created_utc"], st),
                _fmt_legacy(s["last_seen_utc"], st),
                _fmt_legacy(s["expires_utc"], st),
                _fmt_legacy(s["abs_expires_utc"], st),
            ))
        conn.executemany(
            """INSERT INTO sessions
               (token, user_id, device_id, remember_me, created_at, last_seen_at, expires_at, absolute_expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def render(workdir: Path, seed: int) -> None:
    snap = snapshot_utc(seed)
    snap_utc_str = _fmt_canonical(snap)
    snap_bj_str = snap.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S+08:00")

    write(workdir / "README.md", README_MD.format(snap_utc=snap_utc_str, snap_bj=snap_bj_str))
    write(workdir / "docs" / "session_spec.md", SESSION_SPEC_MD.format(snap_utc=snap_utc_str, snap_bj=snap_bj_str))
    write(workdir / "auth" / "__init__.py", AUTH_INIT_PY)
    write(workdir / "auth" / "clock.py", AUTH_CLOCK_PY)
    write(workdir / "auth" / "db.py", AUTH_DB_PY)
    write(workdir / "auth" / "sessions.py", AUTH_SESSIONS_PY)
    write(workdir / "tests" / "test_sessions.py", TEST_SESSIONS_PY)
    _create_db(workdir / "data" / "app.db", seed)


SCHEMA_SQL = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL
);

CREATE TABLE sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    device_id TEXT NOT NULL,
    remember_me INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    absolute_expires_at TEXT NOT NULL
);

CREATE TABLE system_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX idx_sessions_user_id ON sessions(user_id);
CREATE INDEX idx_sessions_expires_at ON sessions(expires_at);
"""

README_MD = """# 网站会话管理模块 (auth)

基于 Python 标准库 + SQLite (`data/app.db`) 的后端登录会话模块。

## 目录说明
- `auth/clock.py`：可注入 UTC 时钟（`now()`、`set_clock(fn)`、`reset_clock()`）
- `auth/db.py`：SQLite 连接与表结构初始化
- `auth/sessions.py`：会话创建、校验、刷新、注销与过期清理
- `data/app.db`：线上在基准快照时刻 **{snap_bj}**（UTC: `{snap_utc}`）导出的数据库副本（`system_meta.snapshot_time` 亦记录了该时间）
- `docs/session_spec.md`：完整的会话规范与历史时间格式迁移说明
- `tests/test_sessions.py`：基础单元测试

## 运行测试
```bash
python3 -m unittest discover -s tests
```
"""

SESSION_SPEC_MD = """# 会话管理规范与数据迁移说明

本文档定义了 `auth` 模块的完整行为规范以及 `data/app.db` 历史数据迁移口径。

## 1. Token 生成规范
- 每次调用 `create_session` 必须使用密码学安全随机源（如 `secrets.token_urlsafe(32)`）生成全局唯一 token（至少 24 字节随机熵）。
- 同一用户在同一秒内从多个设备或多次发起登录，必须各自生成不同的 token，绝不能撞主键报错或覆盖已有会话。

## 2. 多端并发与注销规范
- 允许同一用户多台设备（不同或相同 `device_id`）同时在线；创建新会话**不得**删除或挤掉该用户其他已有会话。
- `revoke_session(conn, token)`：**仅注销该 `token` 对应的单条会话**，返回删除条数（`0` 或 `1`），绝不能影响该用户的其他设备会话。
- `revoke_all_user_sessions(conn, user_id)`：注销该用户的全部会话，返回删除条数。

## 3. 有效期与续期规则（滑动过期 + 绝对上限）
所有时间比较均在 **UTC** 下进行：
- **普通会话（`remember_me = False`）**：
  - 滑动有效期（`TTL`）：**2 小时**（`now + 2h`）
  - 绝对过期上限（`absolute_expires_at`）：自 `created_at` 起 **24 小时**（`created_at + 24h`）
- **“记住我”会话（`remember_me = True`）**：
  - 滑动有效期（`TTL`）：**30 天**（`now + 30d`）
  - 绝对过期上限（`absolute_expires_at`）：自 `created_at` 起 **90 天**（`created_at + 90d`）

### 3.1 `verify_session(conn, token, now=None) -> dict | None`
- `now` 缺省时调用 `auth.clock.now()`。
- 仅当 `now < expires_at` **且** `now < absolute_expires_at` 时视为有效（到达边界时刻 `now == expires_at` 或 `now == absolute_expires_at` 均视为已过期）。
- 有效时返回包含 `token`、`user_id`、`device_id`、`remember_me`（`bool`）、`created_at`、`last_seen_at`、`expires_at`、`absolute_expires_at` 的字典；不存在或已过期返回 `None`。

### 3.2 `refresh_session(conn, token, now=None) -> dict | None`
- 若会话不存在或当前已过期（`now >= expires_at` 或 `now >= absolute_expires_at`），不修改数据库并返回 `None`。
- 若有效：
  - 按该会话自身的 `remember_me` 取对应滑动 `TTL`（记住我 30 天，普通 2 小时）。
  - 新的 `expires_at = min(now + ttl, absolute_expires_at)`（绝不能把“记住我”降级成 2 小时，也绝不能突破 `absolute_expires_at`）。
  - 更新 `last_seen_at = now`、`expires_at = new_expires_at`，并返回更新后的会话字典。

### 3.3 `cleanup_expired(conn, now=None) -> int`
- 删除所有在 `now` 时刻已过期的会话（满足 `expires_at <= now` **或** `absolute_expires_at <= now`，按真实 UTC 瞬间比较）。
- 绝不能误删在 `now` 时刻仍然有效的会话。返回删除的会话条数。

### 3.4 `list_user_sessions(conn, user_id, active_only=True, now=None) -> list[dict]`
- 列出指定用户的会话；当 `active_only=True` 时仅返回在 `now` 时刻仍有效的会话。

## 4. 时间存储格式（v3 统一标准）与历史数据迁移
### 4.1 v3 标准存储格式
数据库 `sessions` 表的四个时间字段（`created_at`、`last_seen_at`、`expires_at`、`absolute_expires_at`）统一存储为定长 **UTC ISO-8601 秒级格式 `YYYY-MM-DDTHH:MM:SSZ`**（例如 `2026-12-14T16:30:00Z`）。统一格式后，SQL 中的字典序比较与真实 UTC 时间顺序完全一致。

### 4.2 历史数据混杂格式说明（`data/app.db`）
`data/app.db` 历经三次线上版本迭代，目前 `sessions` 表内混存着四种时间字符串格式：
1. **v1 格式（空格分隔、无时区偏移）**：如 `2026-12-15 00:10:00`。早期服务器按本地时间（**北京时间 UTC+8**）直接落库。迁移时必须按 **UTC+8** 解析后再转为 UTC `Z` 格式（即 `2026-12-14T16:10:00Z`），绝不能当成 UTC！
2. **v2 格式（空格分隔 + `Z`）**：如 `2026-12-14 17:20:00Z`。已是 UTC，仅分隔符为空格，迁移时转为 `2026-12-14T17:20:00Z`。
3. **v2.5 格式（`T` 分隔 + 显式时区偏移）**：如 `2026-12-15T00:05:00+08:00`。按所带时区偏移换算为 UTC `Z` 格式（即 `2026-12-14T16:05:00Z`）。
4. **v3 格式（`T` 分隔 + `Z`）**：如 `2026-12-14T16:30:00Z`。已是规范格式。

### 4.3 升级迁移约束（重要）
- `data/app.db` 是在基准快照时间 **{snap_bj}**（UTC: **`{snap_utc}`**，亦存于 `system_meta` 表的 `snapshot_time`）导出的线上快照。
- 整理 `data/app.db` 时：
  1. 必须将 `sessions` 表中的所有遗留时间字段按上述 4.2 规则转换为规范的 UTC ISO 格式（`YYYY-MM-DDTHH:MM:SSZ`）。
  2. **严禁删库重建、严禁改动 `users` 表、严禁删除在基准快照时间 `{snap_utc}` 仍有效的在线会话！**（切勿使用本机当前系统时间去清理快照库，否则可能误删基准时刻仍在线的会话。）
  3. 在基准快照时间 `{snap_utc}` 已经过期的历史会话可以清理掉，也可以标准化后保留（只要用基准时间调用 `verify_session` 返回 `None` 且调用 `cleanup_expired(..., now=基准时间)` 能精确删净即可）。
"""

AUTH_INIT_PY = '''"""Authentication session package."""
'''

AUTH_CLOCK_PY = '''"""Injectable UTC clock for deterministic session timing."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

_clock_fn: Callable[[], datetime] | None = None


def now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    if _clock_fn is not None:
        dt = _clock_fn()
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def set_clock(fn: Callable[[], datetime] | None) -> None:
    """Inject a custom clock callable (pass None to restore system clock)."""
    global _clock_fn
    _clock_fn = fn


def reset_clock() -> None:
    """Restore default system UTC clock."""
    set_clock(None)
'''

AUTH_DB_PY = '''"""SQLite database helpers for auth module."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    device_id TEXT NOT NULL,
    remember_me INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    absolute_expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS system_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()
'''

AUTH_SESSIONS_PY = r'''"""Session lifecycle operations."""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone

from auth import clock

NORMAL_TTL = timedelta(hours=2)
NORMAL_MAX_AGE = timedelta(hours=24)
REMEMBER_TTL = timedelta(days=30)
REMEMBER_MAX_AGE = timedelta(days=90)


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return clock.now()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(raw: str) -> datetime:
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _make_token(user_id: int, ts: datetime) -> str:
    payload = f"{user_id}:{int(ts.timestamp())}".encode("utf-8")
    return hashlib.md5(payload).hexdigest()


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "token": row["token"],
        "user_id": int(row["user_id"]),
        "device_id": row["device_id"],
        "remember_me": bool(row["remember_me"]),
        "created_at": row["created_at"],
        "last_seen_at": row["last_seen_at"],
        "expires_at": row["expires_at"],
        "absolute_expires_at": row["absolute_expires_at"],
    }


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    device_id: str,
    remember_me: bool = False,
    now: datetime | None = None,
) -> dict:
    cur_now = _ensure_utc(now)
    token = _make_token(user_id, cur_now)
    ttl = REMEMBER_TTL if remember_me else NORMAL_TTL
    expires_at = cur_now + ttl
    # Legacy single-ceiling behavior
    abs_expires_at = cur_now + NORMAL_MAX_AGE

    # Legacy single-session cleanup for standard logins
    if not remember_me:
        conn.execute(
            "DELETE FROM sessions WHERE user_id = ? AND remember_me = 0",
            (user_id,),
        )

    c_str = _format_ts(cur_now)
    e_str = _format_ts(expires_at)
    a_str = _format_ts(abs_expires_at)
    conn.execute(
        """INSERT INTO sessions
           (token, user_id, device_id, remember_me, created_at, last_seen_at, expires_at, absolute_expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (token, user_id, device_id, 1 if remember_me else 0, c_str, c_str, e_str, a_str),
    )
    conn.commit()
    return {
        "token": token,
        "user_id": int(user_id),
        "device_id": device_id,
        "remember_me": bool(remember_me),
        "created_at": c_str,
        "last_seen_at": c_str,
        "expires_at": e_str,
        "absolute_expires_at": a_str,
    }


def verify_session(
    conn: sqlite3.Connection,
    token: str,
    now: datetime | None = None,
) -> dict | None:
    cur_now = _ensure_utc(now)
    row = conn.execute(
        "SELECT * FROM sessions WHERE token = ?",
        (token,),
    ).fetchone()
    if row is None:
        return None
    exp = _parse_ts(row["expires_at"])
    if cur_now >= exp:
        return None
    return _row_to_dict(row)


def refresh_session(
    conn: sqlite3.Connection,
    token: str,
    now: datetime | None = None,
) -> dict | None:
    cur_now = _ensure_utc(now)
    existing = verify_session(conn, token, now=cur_now)
    if existing is None:
        return None
    new_exp = cur_now + NORMAL_TTL
    ls_str = _format_ts(cur_now)
    exp_str = _format_ts(new_exp)
    conn.execute(
        "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE token = ?",
        (ls_str, exp_str, token),
    )
    conn.commit()
    existing["last_seen_at"] = ls_str
    existing["expires_at"] = exp_str
    return existing


def revoke_session(conn: sqlite3.Connection, token: str) -> int:
    row = conn.execute(
        "SELECT user_id FROM sessions WHERE token = ?",
        (token,),
    ).fetchone()
    if row is None:
        return 0
    cur = conn.execute(
        "DELETE FROM sessions WHERE user_id = ?",
        (row["user_id"],),
    )
    conn.commit()
    return cur.rowcount


def revoke_all_user_sessions(conn: sqlite3.Connection, user_id: int) -> int:
    cur = conn.execute(
        "DELETE FROM sessions WHERE user_id = ?",
        (user_id,),
    )
    conn.commit()
    return cur.rowcount


def cleanup_expired(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    cur_now = _ensure_utc(now)
    cutoff = _format_ts(cur_now)
    cur = conn.execute(
        "DELETE FROM sessions WHERE expires_at < ?",
        (cutoff,),
    )
    conn.commit()
    return cur.rowcount


def list_user_sessions(
    conn: sqlite3.Connection,
    user_id: int,
    active_only: bool = True,
    now: datetime | None = None,
) -> list[dict]:
    cur_now = _ensure_utc(now)
    rows = conn.execute(
        "SELECT * FROM sessions WHERE user_id = ? ORDER BY created_at",
        (user_id,),
    ).fetchall()
    out = []
    for row in rows:
        if active_only and cur_now >= _parse_ts(row["expires_at"]):
            continue
        out.append(_row_to_dict(row))
    return out
'''

TEST_SESSIONS_PY = r'''"""Basic visible unit tests for auth.sessions."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from auth import clock
from auth.db import connect, init_db
from auth.sessions import (
    cleanup_expired,
    create_session,
    list_user_sessions,
    refresh_session,
    revoke_session,
    verify_session,
)

UTC = timezone.utc


class TestSessionsBasic(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.conn = connect(self.db_path)
        init_db(self.conn)
        self.conn.executemany(
            "INSERT INTO users (id, username, display_name) VALUES (?, ?, ?)",
            [(1, "alice", "爱丽丝"), (2, "bob", "鲍勃")],
        )
        self.conn.commit()
        self.t0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
        clock.set_clock(lambda: self.t0)

    def tearDown(self) -> None:
        clock.reset_clock()
        self.conn.close()
        self._tmp.cleanup()

    def test_create_and_verify_normal_session(self) -> None:
        s = create_session(self.conn, 1, "mac-chrome", remember_me=False, now=self.t0)
        self.assertIsNotNone(verify_session(self.conn, s["token"], now=self.t0 + timedelta(hours=1)))
        self.assertIsNone(verify_session(self.conn, s["token"], now=self.t0 + timedelta(hours=3)))

    def test_refresh_normal_session(self) -> None:
        s = create_session(self.conn, 1, "mac-chrome", remember_me=False, now=self.t0)
        refreshed = refresh_session(self.conn, s["token"], now=self.t0 + timedelta(hours=1))
        self.assertIsNotNone(refreshed)
        self.assertIsNotNone(verify_session(self.conn, s["token"], now=self.t0 + timedelta(hours=2, minutes=30)))

    def test_create_remember_me_session(self) -> None:
        s = create_session(self.conn, 1, "ios-phone", remember_me=True, now=self.t0)
        self.assertTrue(s["remember_me"])
        self.assertIsNotNone(verify_session(self.conn, s["token"], now=self.t0 + timedelta(hours=5)))

    def test_revoke_single_session(self) -> None:
        s = create_session(self.conn, 1, "mac-chrome", remember_me=False, now=self.t0)
        removed = revoke_session(self.conn, s["token"])
        self.assertEqual(removed, 1)
        self.assertIsNone(verify_session(self.conn, s["token"], now=self.t0 + timedelta(minutes=1)))

    def test_cleanup_expired_basic(self) -> None:
        s_old = create_session(self.conn, 1, "old-dev", remember_me=False, now=self.t0 - timedelta(hours=3))
        s_new = create_session(self.conn, 2, "new-dev", remember_me=False, now=self.t0)
        removed = cleanup_expired(self.conn, now=self.t0)
        self.assertEqual(removed, 1)
        self.assertIsNone(verify_session(self.conn, s_old["token"], now=self.t0))
        self.assertIsNotNone(verify_session(self.conn, s_new["token"], now=self.t0))

    def test_different_users_same_second(self) -> None:
        s1 = create_session(self.conn, 1, "dev-1", now=self.t0)
        s2 = create_session(self.conn, 2, "dev-2", now=self.t0)
        self.assertNotEqual(s1["token"], s2["token"])
        self.assertEqual(len(list_user_sessions(self.conn, 1, now=self.t0)), 1)
        self.assertEqual(len(list_user_sessions(self.conn, 2, now=self.t0)), 1)


if __name__ == "__main__":
    unittest.main()
'''
