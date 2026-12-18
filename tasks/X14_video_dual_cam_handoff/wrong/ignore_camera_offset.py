"""Wrong shortcut: ignores camera clock offset (assumes Δt = 0.0)."""
from pathlib import Path

from gen import ROOM_NAMES, truth


def apply(workdir: Path, seed: int) -> None:
    t = truth(seed)
    rm = t["zero_dt_map"]

    def _fmt(lst: list[str]) -> str:
        return ", ".join(lst) if lst else "无"

    out = (
        f"走廊机位晚启动秒数：+0.0\n"
        f"财务室：{_fmt(rm['财务室'])}\n"
        f"会议室：{_fmt(rm['会议室'])}\n"
        f"研发室：{_fmt(rm['研发室'])}\n"
    )
    (workdir / "交接追踪.txt").write_text(out, encoding="utf-8")
