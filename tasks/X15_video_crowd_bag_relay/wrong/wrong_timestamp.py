"""Wrong shortcut: reports box put-down/arrival time instead of the final carrier's pickup time."""
from pathlib import Path

from gen import DELIVERABLE_NAME, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    wrong_sec = max(0, int(t["last_swap_sec"]) - 3)
    wmmss = f"{wrong_sec // 60:02d}:{wrong_sec % 60:02d}"
    out = (
        f"最终出口：{t['final_exit']}\n"
        f"经手人数：{t['n_carriers']}\n"
        f"最后换手时间：{wmmss}\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out, encoding="utf-8")
