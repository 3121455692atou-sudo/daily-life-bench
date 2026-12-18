"""常见错误：N天前继续用 replace(day=day-n)，跨月/跨闰年直接抛 ValueError."""
from __future__ import annotations

from pathlib import Path

from solve import build_parser_code


def apply(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(replace_day_bug=True), encoding="utf-8")
