"""Recalculate supported numeric cells in a submitted workbook. Never run macros."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
import math
import re

from lib.common import norm_text
from lib.xlsx import read_xlsx, ref_to_rc


def cell_number(sd, r: int, c: int) -> float | None:
    """Compute the supported arithmetic from formula text, never from cached XML."""
    seen = set()
    budget = 4096
    ref = r"\$?[A-Z]{1,3}\$?[1-9]\d{0,6}"

    def cell(pos, in_sum=False):
        nonlocal budget
        budget -= 1
        if budget < 0 or pos in seen or len(seen) > 32:
            raise ValueError("invalid dependency")
        item = sd.cells.get(pos)
        if item is None:
            if in_sum:
                return Decimal(0)
            raise ValueError("missing")
        if item.formula is not None:
            seen.add(pos)
            try:
                formula = item.formula.strip().removeprefix("=").upper()
                if len(formula) > 2048:
                    raise ValueError("too long")
                return expr(formula)
            finally:
                seen.remove(pos)
        if item.type == "e" or item.value is None or isinstance(item.value, bool):
            raise ValueError("invalid number")
        if in_sum and isinstance(item.value, str):
            return Decimal(0)  # SUM of a range skips text cells.
        value = norm_text(str(item.value)).replace("¥", "").replace("元", "")
        if value.startswith("(") and value.endswith(")"):
            value = "-" + value[1:-1]
        return Decimal(value.replace(",", ""))

    def expr(raw):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise ValueError("expression limit")
        s = raw.strip()
        if re.fullmatch(ref, s):
            return cell(ref_to_rc(s))
        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", s):
            return Decimal(s)
        if match := re.fullmatch(r"ROUND\(\s*(.+)\s*,\s*(-?\d{1,2})\s*\)", s):
            return expr(match[1]).quantize(Decimal(1).scaleb(-int(match[2])), rounding=ROUND_HALF_UP)
        if match := re.fullmatch(r"SUM\(([^()]*)\)", s):
            total = Decimal(0)
            for token in match[1].split(","):
                part = token.strip()
                if pair := re.fullmatch(rf"({ref})\s*:\s*({ref})", part):
                    (a, b), (x, y) = map(ref_to_rc, pair.groups())
                    if (abs(x - a) + 1) * (abs(y - b) + 1) > budget:
                        raise ValueError("range too large")
                    for i in range(min(a, x), max(a, x) + 1):
                        for j in range(min(b, y), max(b, y) + 1):
                            total += cell((i, j), in_sum=True)
                else:
                    total += expr(part)
            return total
        if re.fullmatch(rf"{ref}(?:\s*\+\s*{ref})+", s):
            return sum(expr(part) for part in s.split("+"))
        raise ValueError("unsupported formula")

    try:
        value = float(cell((r, c)))
        return value if math.isfinite(value) else None
    except (ValueError, InvalidOperation, OverflowError, RecursionError):
        return None


def read_submission(path):
    wb = read_xlsx(path)
    for sheet in wb.sheets.values():
        if sheet.max_row > 5000 or sheet.max_col > 256:
            raise ValueError("交付表有效单元格范围超出题目规模")
        for pos, item in sheet.cells.items():
            if item.formula is not None:
                # Never use a cached result as a substitute for an expression.
                item.value = cell_number(sheet, *pos)
                if item.value is None:
                    raise ValueError(f"{sheet.name} {pos} 公式无法独立重算，请提交数值")
                item.type = "n"
            elif isinstance(item.value, float) and not math.isfinite(item.value):
                raise ValueError(f"{sheet.name} {pos} 含无效数值")
    return wb
