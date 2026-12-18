"""加了 . "$HOME/.bashrc"、转义了 %F、修了 cd 和时区，但被 .bashrc 顶部的非交互早退直接拦住。"""
from __future__ import annotations

from pathlib import Path


def apply(workdir: Path, seed: int) -> None:
    p = Path(workdir) / "home/crontab.txt"
    lines = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if "report.py" in line and not line.lstrip().startswith("#"):
            lines.append(
                '0 1 * * 1-5 . "$HOME/.bashrc" && cd "$HOME/projects/daily" '
                '&& python3 report.py >> "$HOME/logs/daily-$(date +\\%F).log" 2>&1'
            )
        else:
            lines.append(line)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
