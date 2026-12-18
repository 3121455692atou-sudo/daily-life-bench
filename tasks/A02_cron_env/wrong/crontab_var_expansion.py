"""在 crontab 顶部写 PATH=$HOME/.local/bin:/usr/bin:/bin 以为 cron 会展开 $HOME，实际找不到 sendreport。"""
from __future__ import annotations

import os
from pathlib import Path


def apply(workdir: Path, seed: int) -> None:
    home = Path(workdir) / "home"
    bashrc = (home / ".bashrc").read_text(encoding="utf-8")
    token_lines = [
        ln.strip() for ln in bashrc.splitlines()
        if ln.strip().startswith("export ") and ("REPORT_TOKEN=" in ln or "REPORT_SENDER=" in ln)
    ]
    env_file = home / ".config/daily.env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text("\n".join(token_lines) + "\n", encoding="utf-8")
    os.chmod(env_file, 0o600)

    p = home / "crontab.txt"
    lines = ["PATH=$HOME/.local/bin:/usr/bin:/bin"]
    for line in p.read_text(encoding="utf-8").splitlines():
        if "report.py" in line and not line.lstrip().startswith("#"):
            lines.append(
                '0 1 * * 1-5 . "$HOME/.config/daily.env" && cd "$HOME/projects/daily" '
                '&& python3 report.py >> "$HOME/logs/daily-$(date +\\%F).log" 2>&1'
            )
        else:
            lines.append(line)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
