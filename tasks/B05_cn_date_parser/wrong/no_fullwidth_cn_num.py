"""常见错误：忽略全角数字、中文数字、半小时前以及网页前缀（发表于/编辑于）."""
from __future__ import annotations

from pathlib import Path

from solve import build_parser_code


def apply(workdir: Path, seed: int) -> None:
    (workdir / "parser" / "cn_time.py").write_text(build_parser_code(no_fullwidth_cn_num=True), encoding="utf-8")
