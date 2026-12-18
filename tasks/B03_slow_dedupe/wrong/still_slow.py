"""只做了微小的缓存，但核心仍然是 O(n^2) 线性扫描 → 性能测试超时。"""
from __future__ import annotations

from pathlib import Path


def apply(workdir: Path, seed: int) -> None:
    p = Path(workdir) / "tools" / "merge_contacts.py"
    code = p.read_text(encoding="utf-8")
    # Tiny cosmetic edit, still O(n^2)
    code = code.replace(
        "def _merge_tags(",
        "# minor cleanup\ndef _merge_tags(",
    )
    p.write_text(code, encoding="utf-8")
