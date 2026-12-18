"""常见错误：未先将 now 转换到北京时间就直接取年月日."""
from __future__ import annotations

from pathlib import Path

from solve import build_parser_code


def apply(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(no_tz_convert=True), encoding="utf-8")
