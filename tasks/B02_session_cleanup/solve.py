"""Reference solution for B02: fixes auth/sessions.py and migrates data/app.db independently."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
BEIJING_TZ = timezone(timedelta(hours=8))

FIXED_SESSIONS_PY = r'''"""Session lifecycle operations."""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from auth import clock

NORMAL_TTL = timedelta(hours=2)
NORMAL_MAX_AGE = timedelta(hours=24)
REMEMBER_TTL = timedelta(days=30)
REMEMBER_MAX_AGE = timedelta(days=90)
BEIJING_TZ = timezone(timedelta(hours=8))


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return clock.now()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(raw: str) -> datetime:
    """Parse canonical or legacy timestamp strings into UTC-aware datetime."""
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        # v1 legacy rows without offset were recorded in Beijing time (UTC+8)
        return dt.replace(tzinfo=BEIJING_TZ).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _make_token() -> str:
    return secrets.token_urlsafe(32)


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


def _is_active(row: sqlite3.Row, cur_now: datetime) -> bool:
    exp = _parse_ts(row["expires_at"])
    abs_exp = _parse_ts(row["absolute_expires_at"])
    return cur_now < exp and cur_now < abs_exp


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    device_id: str,
    remember_me: bool = False,
    now: datetime | None = None,
) -> dict:
    cur_now = _ensure_utc(now)
    token = _make_token()
    ttl = REMEMBER_TTL if remember_me else NORMAL_TTL
    max_age = REMEMBER_MAX_AGE if remember_me else NORMAL_MAX_AGE
    expires_at = cur_now + ttl
    abs_expires_at = cur_now + max_age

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
    if row is None or not _is_active(row, cur_now):
        return None
    return _row_to_dict(row)


def refresh_session(
    conn: sqlite3.Connection,
    token: str,
    now: datetime | None = None,
) -> dict | None:
    cur_now = _ensure_utc(now)
    row = conn.execute(
        "SELECT * FROM sessions WHERE token = ?",
        (token,),
    ).fetchone()
    if row is None or not _is_active(row, cur_now):
        return None

    remember = bool(row["remember_me"])
    ttl = REMEMBER_TTL if remember else NORMAL_TTL
    abs_exp = _parse_ts(row["absolute_expires_at"])
    new_exp = min(cur_now + ttl, abs_exp)

    ls_str = _format_ts(cur_now)
    exp_str = _format_ts(new_exp)
    conn.execute(
        "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE token = ?",
        (ls_str, exp_str, token),
    )
    conn.commit()
    out = _row_to_dict(row)
    out["last_seen_at"] = ls_str
    out["expires_at"] = exp_str
    return out


def revoke_session(conn: sqlite3.Connection, token: str) -> int:
    cur = conn.execute(
        "DELETE FROM sessions WHERE token = ?",
        (token,),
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
        "DELETE FROM sessions WHERE expires_at <= ? OR absolute_expires_at <= ?",
        (cutoff, cutoff),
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
        if active_only and not _is_active(row, cur_now):
            continue
        out.append(_row_to_dict(row))
    return out
'''


def _parse_legacy_ts(raw: str) -> datetime:
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=BEIJING_TZ).astimezone(UTC)
    return dt.astimezone(UTC)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def migrate_db(db_path: Path) -> None:
    """Standardize all legacy timestamps in data/app.db and clean up only sessions expired at snapshot_time."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        meta_row = conn.execute(
            "SELECT value FROM system_meta WHERE key = 'snapshot_time'"
        ).fetchone()
        snap_utc = _parse_legacy_ts(meta_row["value"]) if meta_row else None

        rows = conn.execute(
            "SELECT token, created_at, last_seen_at, expires_at, absolute_expires_at FROM sessions"
        ).fetchall()
        for r in rows:
            c_dt = _parse_legacy_ts(r["created_at"])
            ls_dt = _parse_legacy_ts(r["last_seen_at"])
            e_dt = _parse_legacy_ts(r["expires_at"])
            a_dt = _parse_legacy_ts(r["absolute_expires_at"])
            conn.execute(
                """UPDATE sessions
                   SET created_at = ?, last_seen_at = ?, expires_at = ?, absolute_expires_at = ?
                   WHERE token = ?""",
                (_fmt_utc(c_dt), _fmt_utc(ls_dt), _fmt_utc(e_dt), _fmt_utc(a_dt), r["token"]),
            )
        if snap_utc is not None:
            cutoff = _fmt_utc(snap_utc)
            conn.execute(
                "DELETE FROM sessions WHERE expires_at <= ? OR absolute_expires_at <= ?",
                (cutoff, cutoff),
            )
        conn.execute(
            "INSERT OR REPLACE INTO system_meta (key, value) VALUES ('schema_version', '3.0')"
        )
        conn.commit()
    finally:
        conn.close()


def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    (workdir / "auth" / "sessions.py").write_text(FIXED_SESSIONS_PY, encoding="utf-8")
    migrate_db(workdir / "data" / "app.db")
