"""逻辑全部正确且很快，但输出改成了不带 BOM 的 utf-8 和 LF 换行符（可见测试能过，字节哈希不对）。"""
from __future__ import annotations

from pathlib import Path

from solve import OPTIMIZED_MERGE_CONTACTS_PY


def apply(workdir: Path, seed: int) -> None:
    code = OPTIMIZED_MERGE_CONTACTS_PY.replace(
        'open(output_path, "w", encoding="utf-8-sig", newline="")',
        'open(output_path, "w", encoding="utf-8", newline="")',
    ).replace(
        'lineterminator="\\r\\n"',
        'lineterminator="\\n"',
    )
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(code, encoding="utf-8")
