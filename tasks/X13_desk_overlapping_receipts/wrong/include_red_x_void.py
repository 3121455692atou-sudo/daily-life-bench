"""Wrong shortcut: includes the receipt crossed out with a red pen X."""
from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    bad_count = t["valid_count"] + 1
    bad_cents = t["total_valid_cents"] + t["r4"]["printed_cents"]
    out = (
        f"有效报销张数：{bad_count}\n"
        f"报销总金额：{bad_cents / 100:.2f}\n"
        f"合计印错单据号：{t['math_err_no']}\n"
    )
    (workdir / "桌面小票核对.txt").write_text(out, encoding="utf-8")
