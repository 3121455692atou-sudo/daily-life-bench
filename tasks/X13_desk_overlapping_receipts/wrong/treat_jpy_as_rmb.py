"""Wrong shortcut: treats Tokyo taxi JPY yen total directly as RMB yuan."""
from pathlib import Path

from gen import truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    jpy_as_rmb_cents = t["r6"]["true_sum_jpy"] * 100
    bad_cents = t["total_valid_cents"] - t["r6"]["valid_rmb_cents"] + jpy_as_rmb_cents
    out = (
        f"有效报销张数：{t['valid_count']}\n"
        f"报销总金额：{bad_cents / 100:.2f}\n"
        f"合计印错单据号：{t['math_err_no']}\n"
    )
    (workdir / "桌面小票核对.txt").write_text(out, encoding="utf-8")
