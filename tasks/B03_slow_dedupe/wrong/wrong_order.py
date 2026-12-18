"""输出顺序按最后出现位置而非首次出现位置。"""
from __future__ import annotations

from pathlib import Path

from solve import OPTIMIZED_MERGE_CONTACTS_PY


def apply(workdir: Path, seed: int) -> None:
    # Fast O(n) dict pop-and-reinsert so it runs fast but outputs in last-appearance order
    fast_wrong_order = OPTIMIZED_MERGE_CONTACTS_PY.replace(
        "        slots: list[tuple[bool, list]] = []\n        by_key: dict[str, list] = {}",
        "        ordered: dict[str, tuple[bool, list]] = {}\n        by_key: dict[str, list] = {}",
    ).replace(
        "            if not key:\n                slots.append((True, row))\n                continue",
        "            if not key:\n                ordered[f'__empty_{idx}'] = (True, row)\n                continue",
    ).replace(
        "                by_key[key] = st\n                slots.append((False, st))",
        "                by_key[key] = st\n                ordered[key] = (False, st)",
    ).replace(
        "            else:\n                if rank > st[1]:",
        "            else:\n                ordered.pop(key, None)\n                ordered[key] = (False, st)\n                if rank > st[1]:",
    ).replace(
        "        for is_empty, payload in slots:",
        "        for is_empty, payload in ordered.values():",
    ).replace(
        "    return len(slots)",
        "    return len(ordered)",
    )
    (Path(workdir) / "tools" / "merge_contacts.py").write_text(fast_wrong_order, encoding="utf-8")
