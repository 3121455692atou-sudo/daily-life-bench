"""Wrong shortcut: ignores the WeChat message canceling one red-pen addition from the photo."""
from __future__ import annotations

from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    ctype = t["chat_canceled_mark"]["type"]
    cprice = t["unit_prices"][ctype]
    bad_points = t["total_points"] + 1
    bad_overcharge = t["overcharge_rmb"] - cprice
    out = (
        f"实装点位总数：{bad_points}\n"
        f"实测乳胶漆面积：{t['paint_area_m2']:.2f}\n"
        f"插座回路布线长度：{t['wire_length_m']:.2f}\n"
        f"工长多报金额：{bad_overcharge:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out, encoding="utf-8")
