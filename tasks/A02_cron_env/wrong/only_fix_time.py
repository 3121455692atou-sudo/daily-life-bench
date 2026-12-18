"""只把调度时间改成了 UTC 01:00，未修 %、env、PATH、cwd。"""
from __future__ import annotations

from pathlib import Path


def apply(workdir: Path, seed: int) -> None:
    p = Path(workdir) / "home/crontab.txt"
    txt = p.read_text(encoding="utf-8")
    p.write_text(txt.replace("0 9 * * 1-5 ", "0 1 * * 1-5 "), encoding="utf-8")
