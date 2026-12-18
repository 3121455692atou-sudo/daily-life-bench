"""同手机号冲突时保留首次出现的记录而非 updated_at 最新的记录。"""
from __future__ import annotations

from pathlib import Path

from solve import OPTIMIZED_MERGE_CONTACTS_PY


def apply(workdir: Path, seed: int) -> None:
    code = OPTIMIZED_MERGE_CONTACTS_PY.replace(
        "                if rank > st[1]:\n                    st[0] = row\n                    st[1] = rank",
        "                pass",
    )
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(code, encoding="utf-8")
