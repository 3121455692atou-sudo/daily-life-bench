"""去掉 date +%F 直接写死日志文件名 daily.log，未按当天日期命名日志。"""
from __future__ import annotations

from pathlib import Path

from solve import solve


def apply(workdir: Path, seed: int) -> None:
    solve(workdir, seed)
    p = Path(workdir) / "home/crontab.txt"
    txt = p.read_text(encoding="utf-8")
    txt = txt.replace('daily-$(date +\\%F).log', "daily.log")
    p.write_text(txt, encoding="utf-8")
