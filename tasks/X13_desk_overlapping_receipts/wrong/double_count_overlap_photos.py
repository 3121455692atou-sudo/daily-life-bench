"""Wrong shortcut: does not deduplicate the 2 receipts appearing in both desk photos."""
from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    # Count both cross-photo duplicates twice!
    bad_count = t["valid_count"] + 2
    bad_cents = t["total_valid_cents"] + t["r1"]["valid_rmb_cents"] + t["r2"]["valid_rmb_cents"]
    out = (
        f"有效报销张数：{bad_count}\n"
        f"报销总金额：{bad_cents / 100:.2f}\n"
        f"合计印错单据号：{t['math_err_no']}\n"
    )
    (workdir / "桌面小票核对.txt").write_text(out, encoding="utf-8")
