"""常见错误：缺年份日期直接套用当年年份，不做跨年回退也不处理 2 月 29 日."""
from __future__ import annotations

from pathlib import Path

from solve import build_parser_code


def apply(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(wrong_year_infer=True), encoding="utf-8")
