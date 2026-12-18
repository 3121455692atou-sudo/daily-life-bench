"""Wrong shortcut: measures horizontal blue wire only, forgetting 1.50m vertical risers per socket."""
from __future__ import annotations

from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    bad_wire_m = t["blue_horiz_mm"] / 1000.0
    missing_m = t["wire_length_m"] - bad_wire_m
    bad_overcharge = t["overcharge_rmb"] + missing_m * t["unit_prices"]["wire"]
    out = (
        f"实装点位总数：{t['total_points']}\n"
        f"实测乳胶漆面积：{t['paint_area_m2']:.2f}\n"
        f"插座回路布线长度：{bad_wire_m:.2f}\n"
        f"工长多报金额：{bad_overcharge:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out, encoding="utf-8")
