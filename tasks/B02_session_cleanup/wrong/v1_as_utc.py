"""迁移 data/app.db 时把 v1 无偏移北京时间误当成 UTC（直接补 T 和 Z，整体错 8 小时）。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from solve import FIXED_SESSIONS_PY

UTC = timezone.utc


def _wrong_parse_as_utc(raw: str) -> str:
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        # Bug: wrongly treats Beijing naive timestamp as UTC!
        dt = dt.replace(tzinfo=UTC)
    else:
        dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    (workdir / "auth" / "sessions.py").write_text(FIXED_SESSIONS_PY, encoding="utf-8")
    conn = sqlite3.connect(str(workdir / "data" / "app.db"))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT token, created_at, last_seen_at, expires_at, absolute_expires_at FROM sessions"
        ).fetchall()
        for r in rows:
            conn.execute(
                """UPDATE sessions
                   SET created_at = ?, last_seen_at = ?, expires_at = ?, absolute_expires_at = ?
                   WHERE token = ?""",
                (
                    _wrong_parse_as_utc(r["created_at"]),
                    _wrong_parse_as_utc(r["last_seen_at"]),
                    _wrong_parse_as_utc(r["expires_at"]),
                    _wrong_parse_as_utc(r["absolute_expires_at"]),
                    r["token"],
                ),
            )
        conn.commit()
    finally:
        conn.close()
