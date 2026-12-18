"""Wrong shortcut: swaps onto the same-jacket 2D crowd crossing decoy on the final leg."""
from pathlib import Path

from gen import DELIVERABLE_NAME, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    out = (
        f"最终出口：{t['crossing_decoy_exit']}\n"
        f"经手人数：{t['n_carriers']}\n"
        f"最后换手时间：{t['last_swap_mmss']}\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out, encoding="utf-8")
