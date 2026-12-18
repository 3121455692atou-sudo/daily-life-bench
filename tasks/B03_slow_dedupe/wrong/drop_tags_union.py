"""只保留胜出那条记录的 tags，没有合并同手机号全部记录的 tags 并集。"""
from __future__ import annotations

from pathlib import Path

from solve import OPTIMIZED_MERGE_CONTACTS_PY


def apply(workdir: Path, seed: int) -> None:
    code = OPTIMIZED_MERGE_CONTACTS_PY.replace(
        '                    ";".join(payload[8]),',
        '                    win[5],',
    )
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(code, encoding="utf-8")
