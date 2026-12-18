"""Reference solution for S09: read only from workdir."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+\[(INFO|WARN|ERROR)\]\s+([^:]+):\s*(.+)$")


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    substring_count: bool = False,
    wrong_top_order: bool = False,
    group_by_module_msg: bool = False,
    modify_log: bool = False,
) -> None:
    log_path = workdir / "app.log"
    lines = log_path.read_text(encoding="utf-8").splitlines()

    levels: Counter[str] = Counter()
    errors: Counter[str] = Counter()

    for ln in lines:
        if substring_count:
            if "INFO" in ln:
                levels["INFO"] += 1
            if "WARN" in ln:
                levels["WARN"] += 1
            if "ERROR" in ln or "error" in ln:
                levels["ERROR"] += 1
        m = LOG_RE.match(ln)
        if not m:
            continue
        lvl, mod, msg = m.group(1), m.group(2).strip(), m.group(3).strip()
        if not substring_count:
            levels[lvl] += 1
        if lvl == "ERROR":
            key = f"{mod}: {msg}" if group_by_module_msg else msg
            errors[key] += 1

    if wrong_top_order:
        top5 = sorted(errors.items(), key=lambda kv: (kv[1], kv[0]))[:5]
    else:
        top5 = errors.most_common(5)

    out_lines = [
        f"INFO：{levels['INFO']}",
        f"WARN：{levels['WARN']}",
        f"ERROR：{levels['ERROR']}",
    ]
    for i, (msg, cnt) in enumerate(top5, start=1):
        out_lines.append(f"TOP{i}：{cnt} | {msg}")

    (workdir / "日志统计.txt").write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    if modify_log:
        log_path.write_text("\n".join(lines[:10]) + "\n", encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
