"""Wrong shortcut: forgets to exclude tiled wet rooms (kitchen/bath/tiled balcony) from paint area."""
from __future__ import annotations

from pathlib import Path

from gen import ROOMS, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    all_rooms_cm2 = sum(t["room_paint_area_cm2"][rm] for rm in ROOMS)
    bad_paint_m2 = all_rooms_cm2 / 10000.0
    extra_m2 = bad_paint_m2 - t["paint_area_m2"]
    bad_overcharge = t["overcharge_rmb"] - extra_m2 * t["unit_prices"]["paint"]
    out = (
        f"实装点位总数：{t['total_points']}\n"
        f"实测乳胶漆面积：{bad_paint_m2:.2f}\n"
        f"插座回路布线长度：{t['wire_length_m']:.2f}\n"
        f"工长多报金额：{bad_overcharge:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out, encoding="utf-8")
