"""常见错误：中午/下午/晚上直接 +12，导致 中午12点/下午12点/晚上12点 变成 24 点报错，凌晨12点算成 12:00."""
from __future__ import annotations

from pathlib import Path

from solve import build_parser_code


def apply(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(noon_plus_12=True), encoding="utf-8")
