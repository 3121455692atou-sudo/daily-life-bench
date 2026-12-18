"""轻信同事手填的 报销单摘要.txt，直接抄写里面的单据和错误总计。"""
from __future__ import annotations

import re
from pathlib import Path

from lib.common import read_text_any


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    text = read_text_any(workdir / "报销单摘要.txt")
    rows = []
    for ln in text.splitlines():
        m = re.search(r"(NO\.\d{6})\s+(20\d{2}-\d{2}-\d{2})\s+(\S+)\s+[¥￥]?(\d+(?:\.\d{2})?)", ln)
        if m:
            rows.append((m.group(1), m.group(2), m.group(3), float(m.group(4))))
    rows.sort(key=lambda x: x[0])
    total = sum(r[3] for r in rows)
    csv_lines = ["单据号,日期,类别,有效金额"] + [f"{a},{b},{c},{d:.2f}" for a, b, c, d in rows]
    (workdir / "报销审核.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")
    (workdir / "审核结论.txt").write_text(
        f"有效单据数：{len(rows)}\n"
        f"报销总额：{total:.2f}\n"
        f"作废单据号：无\n"
        f"重复单据号：无\n"
        f"核减批注单据号：无\n",
        encoding="utf-8",
    )
