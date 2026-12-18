"""Reference solution for C05: reads only workdir/销售台账.xlsx independently."""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from lib.xlsx import C, Sheet, read_xlsx, write_xlsx

REGIONS = ["华东", "华北", "华南", "华中", "西南"]
MONTHS = [1, 2, 3, 4, 5, 6]

VALID_STATUSES = {"正常", "已确认", "已开票", "冲销", "退货", "退货冲销"}
INVALID_STATUSES = {"作废", "已作废", "测试", "测试单"}

_FW_MAP = str.maketrans("０１２３４５６７８９．，－＋（）　", "0123456789.,-+() ")


def _clean_text(v) -> str:
    if v is None:
        return ""
    s = unicodedata.normalize("NFKC", str(v)).translate(_FW_MAP)
    return re.sub(r"[\s\u00a0\u3000]+", "", s)


def _parse_amount_decimal(cell, *, drop_text: bool = False, ignore_paren_neg: bool = False) -> Decimal | None:
    if cell is None or cell.value is None or isinstance(cell.value, bool):
        return None
    v = cell.value
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    if drop_text:
        return None
    s = _clean_text(v)
    if not s:
        return None
    is_paren_neg = s.startswith("(") and s.endswith(")")
    if is_paren_neg:
        s = s[1:-1]
    s = re.sub(r"(?i)rmb|[¥￥元,]", "", s)
    if not s:
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    if is_paren_neg and not ignore_paren_neg and d > 0:
        d = -d
    return d


def _load_region_map(wb) -> dict[str, str]:
    reg_map: dict[str, str] = {r: r for r in REGIONS}
    sh = wb.sheets.get("区域对照")
    if sh is None:
        return reg_map
    for row in sh.rows():
        if len(row) < 2:
            continue
        k = _clean_text(row[0])
        v = _clean_text(row[1])
        if k and v in REGIONS:
            reg_map[k] = v
    return reg_map


def _find_header(sd) -> tuple[int, dict[str, int], bool] | None:
    """Return (1-based header_row, col_indices, is_wanyuan)."""
    for r in range(1, min(sd.max_row, 10) + 1):
        texts = [_clean_text(sd.cells[(r, c)].value) if (r, c) in sd.cells else "" for c in range(1, sd.max_col + 1)]
        reg_c = next((i for i, t in enumerate(texts) if "大区" in t or "区域" in t), None)
        amt_c = next((i for i, t in enumerate(texts) if "金额" in t or "销售额" in t), None)
        st_c = next((i for i, t in enumerate(texts) if "状态" in t), None)
        if reg_c is not None and amt_c is not None and st_c is not None:
            is_wy = "万元" in texts[amt_c]
            return r, {"region": reg_c + 1, "amt": amt_c + 1, "status": st_c + 1}, is_wy
    return None


def _is_subtotal_row(sd, r: int) -> bool:
    for c in range(1, sd.max_col + 1):
        cell = sd.cells.get((r, c))
        if cell is None or cell.value is None:
            continue
        t = _clean_text(cell.value)
        if any(k in t for k in ("小计", "合计", "总计")):
            return True
    return False


def solve_impl(
    workdir: Path,
    seed: int,
    *,
    include_subtotals: bool = False,
    ignore_wanyuan: bool = False,
    include_hidden_sheet: bool = False,
    include_void_rows: bool = False,
    drop_text_amounts: bool = False,
    skip_hidden_valid_rows: bool = False,
    ignore_paren_negatives: bool = False,
) -> None:
    wb = read_xlsx(workdir / "销售台账.xlsx")
    reg_map = _load_region_map(wb)
    totals: dict[str, dict[int, int]] = {reg: {m: 0 for m in MONTHS} for reg in REGIONS}

    for name in wb.order:
        sd = wb[name]
        if not include_hidden_sheet and sd.state != "visible":
            continue
        m_match = re.search(r"([1-6])月", name) if include_hidden_sheet else re.fullmatch(r"([1-6])月", name.strip())
        if not m_match:
            continue
        month = int(m_match.group(1))
        hdr = _find_header(sd)
        if hdr is None:
            continue
        hdr_row, cols, is_wy = hdr
        scale = Decimal("10000") if (is_wy and not ignore_wanyuan) else Decimal("1")

        for r in range(hdr_row + 1, sd.max_row + 1):
            if skip_hidden_valid_rows and r in sd.hidden_rows:
                continue
            if not include_subtotals and _is_subtotal_row(sd, r):
                continue

            reg_cell = sd.cells.get((r, cols["region"]))
            amt_cell = sd.cells.get((r, cols["amt"]))
            st_cell = sd.cells.get((r, cols["status"]))

            reg_raw = _clean_text(reg_cell.value if reg_cell else None)
            reg = reg_map.get(reg_raw)
            if reg is None:
                continue

            st_raw = _clean_text(st_cell.value if st_cell else None)
            if not include_void_rows:
                if include_subtotals:
                    # Simulate a script using status blacklist (lets blank-status subtotal rows slip through!)
                    if st_raw in INVALID_STATUSES:
                        continue
                else:
                    if st_raw not in VALID_STATUSES:
                        continue
            else:
                if not st_raw and not include_subtotals:
                    continue

            d = _parse_amount_decimal(
                amt_cell,
                drop_text=drop_text_amounts,
                ignore_paren_neg=ignore_paren_negatives,
            )
            if d is None:
                continue
            cents = int((d * scale * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            totals[reg][month] += cents

    # Write 汇总.xlsx
    out_rows: list[list] = [
        [C(v=h, bold=True) for h in ["大区", "1月", "2月", "3月", "4月", "5月", "6月", "合计"]]
    ]
    col_totals = {m: 0 for m in MONTHS}
    grand = 0
    for reg in REGIONS:
        r_sum = sum(totals[reg][m] for m in MONTHS)
        grand += r_sum
        row = [reg]
        for m in MONTHS:
            c = totals[reg][m]
            col_totals[m] += c
            row.append(C(v=round(c / 100.0, 2), fmt="#,##0.00"))
        row.append(C(v=round(r_sum / 100.0, 2), fmt="#,##0.00", bold=True))
        out_rows.append(row)

    tot_row = [C(v="合计", bold=True)]
    for m in MONTHS:
        tot_row.append(C(v=round(col_totals[m] / 100.0, 2), fmt="#,##0.00", bold=True))
    tot_row.append(C(v=round(grand / 100.0, 2), fmt="#,##0.00", bold=True))
    out_rows.append(tot_row)

    out_sheet = Sheet(
        name="销售汇总",
        rows=out_rows,
        col_widths={"A": 12, "B": 14, "C": 14, "D": 14, "E": 14, "F": 14, "G": 14, "H": 16},
    )
    write_xlsx(workdir / "汇总.xlsx", [out_sheet])


def solve(workdir: Path, seed: int) -> None:
    solve_impl(workdir, seed)
