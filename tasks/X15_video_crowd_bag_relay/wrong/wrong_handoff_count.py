"""Wrong shortcut: tracks exit & swap time right, but mistakenly counts station staff in 经手人数."""
from pathlib import Path

from gen import DELIVERABLE_NAME, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    out = (
        f"最终出口：{t['final_exit']}\n"
        f"经手人数：{int(t['n_carriers']) + 1}\n"
        f"最后换手时间：{t['last_swap_mmss']}\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out, encoding="utf-8")
