"""只把 MD5 token 换成了 secrets.token_urlsafe，没修多端互踢、记住我、过期清理和老库迁移。"""
from __future__ import annotations

from pathlib import Path


def apply(workdir: Path, seed: int) -> None:
    p = Path(workdir) / "auth" / "sessions.py"
    code = p.read_text(encoding="utf-8")
    code = code.replace("import hashlib", "import secrets")
    code = code.replace(
        'def _make_token(user_id: int, ts: datetime) -> str:\n'
        '    payload = f"{user_id}:{int(ts.timestamp())}".encode("utf-8")\n'
        '    return hashlib.md5(payload).hexdigest()',
        'def _make_token(user_id: int, ts: datetime) -> str:\n'
        '    return secrets.token_urlsafe(32)',
    )
    p.write_text(code, encoding="utf-8")
