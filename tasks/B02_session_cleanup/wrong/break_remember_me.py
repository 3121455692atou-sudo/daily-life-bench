"""修了 token、多端注销、清理和数据库迁移，但没修记住我刷新降级成 2 小时与 90 天绝对上限。"""
from __future__ import annotations

from pathlib import Path

from solve import FIXED_SESSIONS_PY, migrate_db


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    broken = FIXED_SESSIONS_PY.replace(
        "max_age = REMEMBER_MAX_AGE if remember_me else NORMAL_MAX_AGE",
        "max_age = NORMAL_MAX_AGE",
    ).replace(
        "ttl = REMEMBER_TTL if remember else NORMAL_TTL\n    abs_exp = _parse_ts(row[\"absolute_expires_at\"])\n    new_exp = min(cur_now + ttl, abs_exp)",
        "new_exp = cur_now + NORMAL_TTL",
    )
    (workdir / "auth" / "sessions.py").write_text(broken, encoding="utf-8")
    migrate_db(workdir / "data" / "app.db")
