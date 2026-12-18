"""把手机号为空的行也按空键合并去重了。"""
from __future__ import annotations

from pathlib import Path

from solve import OPTIMIZED_MERGE_CONTACTS_PY


def apply(workdir: Path, seed: int) -> None:
    code = OPTIMIZED_MERGE_CONTACTS_PY.replace(
        "            if not key:\n                slots.append((True, row))\n                continue",
        "            # Bug: treats empty phone as a normal deduplication key ''",
    )
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(code, encoding="utf-8")
