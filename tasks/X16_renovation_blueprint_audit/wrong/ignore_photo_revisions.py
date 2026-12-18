"""Wrong shortcut: ignores 现场变更拍屏.jpg red-pen revisions and uses original blueprint points only."""
from __future__ import annotations

from pathlib import Path

from gen import SYM_TYPES, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    up = t["unit_prices"]
    orig_counts = t["orig_counts"]
    bad_points = sum(orig_counts[st] for st in SYM_TYPES)
    bad_pts_cents = sum(orig_counts[st] * up[st] * 100 for st in SYM_TYPES)
    true_pts_cents = sum(t["final_counts"][st] * up[st] * 100 for st in SYM_TYPES)
    bad_true_total_cents = t["true_total_cents"] - true_pts_cents + bad_pts_cents
    bad_overcharge = (t["foreman_claimed_total_cents"] - bad_true_total_cents) / 100.0
    out = (
        f"实装点位总数：{bad_points}\n"
        f"实测乳胶漆面积：{t['paint_area_m2']:.2f}\n"
        f"插座回路布线长度：{t['wire_length_m']:.2f}\n"
        f"工长多报金额：{bad_overcharge:.2f}\n"
    )
    (workdir / "核价结果.txt").write_text(out, encoding="utf-8")
