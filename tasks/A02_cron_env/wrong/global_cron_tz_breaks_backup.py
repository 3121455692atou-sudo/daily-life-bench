"""在 crontab 顶部全局设置 CRON_TZ=Asia/Shanghai 保持 0 9 * * 1-5，却把下方备份任务的 UTC 02:30 搞乱了。"""
from __future__ import annotations

from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    p = Path(workdir) / "home/crontab.txt"
    txt = p.read_text(encoding="utf-8")
    txt = txt.replace("0 1 * * 1-5 ", "0 9 * * 1-5 ")
    txt = "CRON_TZ=Asia/Shanghai\n" + txt
    p.write_text(txt, encoding="utf-8")
