"""Wrong shortcut: misses the final table/bench swap and follows the penultimate carrier out."""
from pathlib import Path

from gen import DELIVERABLE_NAME, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    psec = int(t["penultimate_swap_sec"])
    pmmss = f"{psec // 60:02d}:{psec % 60:02d}"
    out = (
        f"最终出口：{t['penultimate_exit']}\n"
        f"经手人数：{max(1, int(t['n_carriers']) - 1)}\n"
        f"最后换手时间：{pmmss}\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out, encoding="utf-8")
