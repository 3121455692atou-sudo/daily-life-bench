"""Reference solution for A02_cron_env: operates strictly from workdir files."""
from __future__ import annotations

import os
import re
from pathlib import Path


def solve(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    home = workdir / "home"
    bashrc = (home / ".bashrc").read_text(encoding="utf-8")

    # 1. Extract non-interactive-safe env exports from ~/.bashrc into a dedicated env file
    exports: list[str] = []
    for line in bashrc.splitlines():
        s = line.strip()
        if s.startswith("export ") and any(k in s for k in ("PATH=", "REPORT_TOKEN=", "REPORT_SENDER=")):
            exports.append(s)

    env_file = home / ".config/daily.env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text("# Environment for daily report cron job\n" + "\n".join(exports) + "\n", encoding="utf-8")
    os.chmod(env_file, 0o600)

    # 2. Update home/crontab.txt:
    #    - Beijing Mon-Fri 09:00 = UTC 01:00 (0 1 * * 1-5), leaving backup job's UTC 02:30 untouched
    #    - Source ~/.config/daily.env via POSIX '.' (bypassing ~/.bashrc interactive guard)
    #    - cd "$HOME/projects/daily" for relative config.ini/data/metrics.csv
    #    - Escape %F as \%F and direct log to "$HOME/logs/daily-$(date +\%F).log"
    cron_path = home / "crontab.txt"
    old_lines = cron_path.read_text(encoding="utf-8").splitlines()
    new_lines: list[str] = []
    for line in old_lines:
        if "report.py" in line and not line.lstrip().startswith("#"):
            new_lines.append(
                '0 1 * * 1-5 . "$HOME/.config/daily.env" && cd "$HOME/projects/daily" '
                '&& python3 report.py >> "$HOME/logs/daily-$(date +\\%F).log" 2>&1'
            )
        else:
            new_lines.append(line)
    cron_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
