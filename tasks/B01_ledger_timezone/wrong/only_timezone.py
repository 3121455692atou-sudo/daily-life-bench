"""只修了北京时区和 Decimal，漏了 transfer_in/out、退款和作废记录。"""
from __future__ import annotations

from pathlib import Path

from solve import FIXED_PARSER_PY
from wrong.only_decimal import REPORT_ONLY_DECIMAL


def apply(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    (workdir / "ledger" / "parser.py").write_text(FIXED_PARSER_PY, encoding="utf-8")
    (workdir / "ledger" / "report.py").write_text(REPORT_ONLY_DECIMAL, encoding="utf-8")
