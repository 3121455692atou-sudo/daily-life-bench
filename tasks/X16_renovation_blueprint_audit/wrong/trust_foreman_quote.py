"""Wrong shortcut: trusts foreman's Excel quote quantities (only catches bottom arithmetic slip)."""
from __future__ import annotations

from pathlib import Path

from gen import SYM_TYPES, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    bad_points = sum(t["foreman_counts"][st] for st in SYM_TYPES)
    bad_paint = t["foreman_paint_m2_x100"] / 100.0
    bad_wire = t["foreman_wire_m_x100"] / 100.0
    # Only catches the bottom arithmetic slip, trusting all foreman quantities & decoy item
    bad_overcharge = float(t["arith_slip"])
    out = (
        f"实装点位总数：{bad_points}\n"
        f"实测乳胶漆面积：{bad_paint:.2f}\n"
        f"插座回路布线长度：{bad_wire:.2f}\n"
        f"工长多报金额：{bad_overcharge:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out, encoding="utf-8")
