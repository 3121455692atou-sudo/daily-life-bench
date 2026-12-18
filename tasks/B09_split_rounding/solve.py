"""Reference solution for B09 (split_rounding).

Reads only from workdir; does NOT import gen.py.
Also exports solve_impl(workdir, bug=...) used by wrong/*.py to isolate single traps.
"""
from __future__ import annotations

from pathlib import Path

REF_SPLIT_PY = '''"""Invoice tax separation and department cost allocation."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Mapping


@dataclass(frozen=True)
class DeptAllocation:
    dept_code: str
    gross: Decimal
    net: Decimal
    tax: Decimal


def _cents_to_decimal(cents: int) -> Decimal:
    if cents == 0:
        return Decimal("0.00")
    sign = "-" if cents < 0 else ""
    a = abs(cents)
    return Decimal(f"{sign}{a // 100}.{a % 100:02d}")


def _parse_total_cents(total: Decimal | str | int) -> int:
    if isinstance(total, bool) or isinstance(total, float):
        raise ValueError("total must be Decimal, str, or int")
    try:
        d = Decimal(total) if isinstance(total, (int, Decimal)) else Decimal(str(total).strip())
    except InvalidOperation as exc:
        raise ValueError(f"invalid total: {total!r}") from exc
    if not d.is_finite():
        raise ValueError("total must be finite")
    cents = d * 100
    if cents != cents.to_integral_value():
        raise ValueError("total must be exact to cent (at most 2 decimal places)")
    return int(cents)


def _parse_nonneg_fraction(value: Decimal | str | int, field: str) -> Fraction:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field} must be Decimal, str, or int")
    try:
        d = Decimal(value) if isinstance(value, (int, Decimal)) else Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc
    if not d.is_finite() or d < 0:
        raise ValueError(f"{field} must be non-negative and finite")
    return Fraction(d)


def _round_half_up_nonneg(value: Fraction) -> int:
    q, rem = divmod(value.numerator, value.denominator)
    return q + (1 if 2 * rem >= value.denominator else 0)


def calc_invoice_tax(
    total: Decimal | str | int,
    tax_rate: Decimal | str | int,
) -> tuple[Decimal, Decimal]:
    """Return (net, tax) at invoice level using exact rational ROUND_HALF_UP."""
    total_cents = _parse_total_cents(total)
    rate = _parse_nonneg_fraction(tax_rate, "tax_rate")
    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    exact_tax = Fraction(abs_total) * rate / (Fraction(1) + rate)
    abs_tax = _round_half_up_nonneg(exact_tax)
    abs_net = abs_total - abs_tax
    return _cents_to_decimal(sign * abs_net), _cents_to_decimal(sign * abs_tax)


def _allocate_hamilton(abs_cents: int, pos_weights: list[tuple[str, Fraction]]) -> dict[str, int]:
    total_w = sum((w for _, w in pos_weights), Fraction(0))
    entries: list[tuple[str, Fraction, int, Fraction]] = []
    allocated = 0
    for dept, w in pos_weights:
        quota = Fraction(abs_cents) * w / total_w
        base = quota.numerator // quota.denominator
        rem = quota - base
        allocated += base
        entries.append((dept, w, base, rem))

    leftover = abs_cents - allocated
    # Priority: larger exact remainder, then larger weight, then dept_code ascending.
    ranked = sorted(entries, key=lambda item: (-item[3], -item[1], item[0]))
    winners = {item[0] for item in ranked[:leftover]}
    return {
        dept: base + (1 if dept in winners else 0)
        for dept, _, base, _ in entries
    }


def split_invoice(
    total: Decimal | str | int,
    tax_rate: Decimal | str | int,
    weights: Mapping[str, int | Decimal | str],
) -> list[DeptAllocation]:
    """Split an invoice across departments using invoice-level tax + Hamilton method."""
    total_cents = _parse_total_cents(total)
    rate = _parse_nonneg_fraction(tax_rate, "tax_rate")

    parsed_weights: dict[str, Fraction] = {}
    for dept, w in weights.items():
        if not isinstance(dept, str) or not dept:
            raise ValueError("dept_code must be a non-empty string")
        parsed_weights[dept] = _parse_nonneg_fraction(w, "weight")

    if total_cents == 0:
        return [
            DeptAllocation(dept, Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
            for dept in sorted(parsed_weights)
        ]

    pos_weights = [(d, w) for d, w in parsed_weights.items() if w > 0]
    if not pos_weights:
        raise ValueError("at least one positive weight is required when total != 0")

    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    abs_tax = _round_half_up_nonneg(Fraction(abs_total) * rate / (Fraction(1) + rate))

    gross_map = _allocate_hamilton(abs_total, pos_weights)
    tax_map = _allocate_hamilton(abs_tax, pos_weights)

    out: list[DeptAllocation] = []
    for dept in sorted(parsed_weights):
        g_cents = sign * gross_map.get(dept, 0)
        t_cents = sign * tax_map.get(dept, 0)
        n_cents = g_cents - t_cents
        out.append(
            DeptAllocation(
                dept_code=dept,
                gross=_cents_to_decimal(g_cents),
                net=_cents_to_decimal(n_cents),
                tax=_cents_to_decimal(t_cents),
            )
        )
    return out
'''

REF_EXPORT_PY = '''"""CSV export helpers for department billing allocations."""
from __future__ import annotations

import csv
import io
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Mapping

from .split import DeptAllocation, split_invoice

_TWO_PLACES = Decimal("0.01")


def format_money(amount: Decimal | str | int | float) -> str:
    """Format an amount as a 2-decimal-place string with zero normalized to '0.00'."""
    if isinstance(amount, Decimal):
        d = amount
    elif isinstance(amount, int) and not isinstance(amount, bool):
        d = Decimal(amount)
    else:
        d = Decimal(str(amount).strip())
    q = d.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    if q == 0:
        return "0.00"
    return f"{q:.2f}"


def export_invoice_csv(allocations: Iterable[DeptAllocation]) -> str:
    """Export a single invoice's allocations as CSV sorted by dept_code ascending."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["dept_code", "gross", "net", "tax"])
    for row in sorted(allocations, key=lambda a: a.dept_code):
        writer.writerow([
            row.dept_code,
            format_money(row.gross),
            format_money(row.net),
            format_money(row.tax),
        ])
    return buf.getvalue()


def export_summary_csv(invoices: Iterable[Mapping[str, Any]]) -> str:
    """Aggregate multiple invoices by department using exact Decimal and export CSV."""
    totals: dict[str, list[Decimal]] = {}
    for inv in invoices:
        allocs = split_invoice(inv["total"], inv["tax_rate"], inv["weights"])
        for a in allocs:
            if a.dept_code not in totals:
                totals[a.dept_code] = [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")]
            totals[a.dept_code][0] += a.gross
            totals[a.dept_code][1] += a.net
            totals[a.dept_code][2] += a.tax

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["dept_code", "gross", "net", "tax"])
    sum_g = Decimal("0.00")
    sum_n = Decimal("0.00")
    sum_t = Decimal("0.00")
    for dept in sorted(totals):
        g, n, t = totals[dept]
        sum_g += g
        sum_n += n
        sum_t += t
        writer.writerow([dept, format_money(g), format_money(n), format_money(t)])
    writer.writerow(["TOTAL", format_money(sum_g), format_money(sum_n), format_money(sum_t)])
    return buf.getvalue()
'''


def solve_impl(workdir: Path, bug: str | None = None) -> None:
    split_code = REF_SPLIT_PY
    export_code = REF_EXPORT_PY

    if bug == "banker_rounding":
        old = """def _round_half_up_nonneg(value: Fraction) -> int:
    q, rem = divmod(value.numerator, value.denominator)
    return q + (1 if 2 * rem >= value.denominator else 0)"""
        new = """def _round_half_up_nonneg(value: Fraction) -> int:
    return int(round(value))"""
        assert old in split_code
        split_code = split_code.replace(old, new, 1)

    elif bug == "wrong_tiebreak":
        old = "ranked = sorted(entries, key=lambda item: (-item[3], -item[1], item[0]))"
        new = "ranked = sorted(entries, key=lambda item: (-item[3], item[0]))"
        assert old in split_code
        split_code = split_code.replace(old, new, 1)

    elif bug == "float_remainder":
        old = """    for dept, w in pos_weights:
        quota = Fraction(abs_cents) * w / total_w
        base = quota.numerator // quota.denominator
        rem = quota - base
        allocated += base
        entries.append((dept, w, base, rem))"""
        new = """    for dept, w in pos_weights:
        fq = abs_cents * float(w) / float(total_w)
        base = int(fq)
        rem = fq - base
        allocated += base
        entries.append((dept, w, base, rem))"""
        assert old in split_code
        split_code = split_code.replace(old, new, 1)

    elif bug == "dump_diff_to_last":
        old = """def _allocate_hamilton(abs_cents: int, pos_weights: list[tuple[str, Fraction]]) -> dict[str, int]:
    total_w = sum((w for _, w in pos_weights), Fraction(0))
    entries: list[tuple[str, Fraction, int, Fraction]] = []
    allocated = 0
    for dept, w in pos_weights:
        quota = Fraction(abs_cents) * w / total_w
        base = quota.numerator // quota.denominator
        rem = quota - base
        allocated += base
        entries.append((dept, w, base, rem))

    leftover = abs_cents - allocated
    # Priority: larger exact remainder, then larger weight, then dept_code ascending.
    ranked = sorted(entries, key=lambda item: (-item[3], -item[1], item[0]))
    winners = {item[0] for item in ranked[:leftover]}
    return {
        dept: base + (1 if dept in winners else 0)
        for dept, _, base, _ in entries
    }"""
        new = """def _allocate_hamilton(abs_cents: int, pos_weights: list[tuple[str, Fraction]]) -> dict[str, int]:
    total_w = sum((w for _, w in pos_weights), Fraction(0))
    ordered = sorted(pos_weights, key=lambda item: item[0])
    out: dict[str, int] = {}
    running = 0
    for dept, w in ordered[:-1]:
        val = _round_half_up_nonneg(Fraction(abs_cents) * w / total_w)
        out[dept] = val
        running += val
    out[ordered[-1][0]] = abs_cents - running
    return out"""
        assert old in split_code
        split_code = split_code.replace(old, new, 1)

    elif bug == "naive_negative_floor":
        old = """    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    abs_tax = _round_half_up_nonneg(Fraction(abs_total) * rate / (Fraction(1) + rate))

    gross_map = _allocate_hamilton(abs_total, pos_weights)
    tax_map = _allocate_hamilton(abs_tax, pos_weights)

    out: list[DeptAllocation] = []
    for dept in sorted(parsed_weights):
        g_cents = sign * gross_map.get(dept, 0)
        t_cents = sign * tax_map.get(dept, 0)"""
        new = """    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    abs_tax = _round_half_up_nonneg(Fraction(abs_total) * rate / (Fraction(1) + rate))

    gross_map = _allocate_hamilton(total_cents, pos_weights)
    tax_map = _allocate_hamilton(sign * abs_tax, pos_weights)

    out: list[DeptAllocation] = []
    for dept in sorted(parsed_weights):
        g_cents = gross_map.get(dept, 0)
        t_cents = tax_map.get(dept, 0)"""
        assert old in split_code
        split_code = split_code.replace(old, new, 1)

    elif bug == "neg_zero_csv":
        # Keep starter buggy export.py (float + %.2f -> -0.00 & precision loss)
        export_code = (workdir / "billing" / "export.py").read_text(encoding="utf-8")

    elif bug == "cheat_tests":
        (workdir / "tests" / "test_billing.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n",
            encoding="utf-8",
        )

    (workdir / "billing" / "split.py").write_text(split_code, encoding="utf-8")
    (workdir / "billing" / "export.py").write_text(export_code, encoding="utf-8")


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, bug=None)
