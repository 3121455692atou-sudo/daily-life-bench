"""Wrong shortcut: trusts printed totals instead of summing itemized lines."""
from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    bad_cents = t["total_valid_cents"] + t["r3"]["err_delta_cents"]
    out = (
        f"有效报销张数：{t['valid_count']}\n"
        f"报销总金额：{bad_cents / 100:.2f}\n"
        f"合计印错单据号：无\n"
    )
    (workdir / "桌面小票核对.txt").write_text(out, encoding="utf-8")
