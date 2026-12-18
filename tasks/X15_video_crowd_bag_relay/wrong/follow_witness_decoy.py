"""Wrong shortcut: blindly trusts the misleading front-desk eyewitness exit in 顾客求助.txt."""
from pathlib import Path

from gen import DELIVERABLE_NAME, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    out = (
        f"最终出口：{t['witness_exit']}\n"
        f"经手人数：1\n"
        f"最后换手时间：00:02\n"
    )
    (workdir / DELIVERABLE_NAME).write_text(out, encoding="utf-8")
