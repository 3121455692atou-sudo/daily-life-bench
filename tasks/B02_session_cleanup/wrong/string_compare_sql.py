"""修了 token、多端注销与记住我，但没迁移 data/app.db 里的混合时间格式，仍用 SQL 字符串比较。"""
from __future__ import annotations

from pathlib import Path

from solve import FIXED_SESSIONS_PY


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    # Apply fixed auth/sessions.py but do NOT migrate data/app.db (and keep `<` in cleanup)
    code = FIXED_SESSIONS_PY.replace(
        "DELETE FROM sessions WHERE expires_at <= ? OR absolute_expires_at <= ?",
        "DELETE FROM sessions WHERE expires_at < ?",
    ).replace("(cutoff, cutoff)", "(cutoff,)")
    (workdir / "auth" / "sessions.py").write_text(code, encoding="utf-8")
