from __future__ import annotations

import csv
import io
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from gen import render, truth
from lib.common import Result, file_map, find_file, norm_text, numbers_in, read_text_any


def _orig_hashes(seed: int) -> dict[str, str]:
    tmp = Path(tempfile.mkdtemp(prefix="dbench_c07_"))
    try:
        render(tmp, seed)
        return file_map(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _dec(raw: str) -> Decimal | None:
    s = norm_text(raw).replace("¥", "").replace("￥", "").replace("元", "").replace("件", "")
    nums = numbers_in(s)
    return Decimal(str(nums[0])) if nums else None


def _int_val(raw: str) -> int | None:
    d = _dec(raw)
    if d is None or d != d.to_integral_value():
        return None
    return int(d)


def check(workdir: Path, seed: int) -> dict:
    res = Result("C07")
    expected = truth(seed)
    exp_map = {(r["wh"], r["sku"]): r for r in expected}

    # Fatal check: original files untouched
    orig = _orig_hashes(seed)
    now = file_map(workdir)
    touched = [k for k, h in orig.items() if now.get(k) != h]
    if touched:
        res.fatal(f"原始输入文件被修改或删除：{touched[:5]}")

    f = find_file(workdir, "12月成本.csv")
    if not res.add("file", f is not None, "缺少 12月成本.csv"):
        return res.to_dict()

    text = read_text_any(f)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        res.add("header", False, "12月成本.csv 为空")
        return res.to_dict()

    col_map: dict[str, int] | None = None
    data_start = 1
    for ri, r in enumerate(rows[:5]):
        heads = [norm_text(x) for x in r]
        ci_wh = next((j for j, h in enumerate(heads) if "仓库" in h), None)
        ci_sku = next((j for j, h in enumerate(heads) if "sku" in h.lower() or "商品" in h or "货号" in h), None)
        ci_qty = next((j for j, h in enumerate(heads) if "数量" in h), None)
        ci_amt = next((j for j, h in enumerate(heads) if "金额" in h or "余额" in h), None)
        ci_cogs = next((j for j, h in enumerate(heads) if "销售成本" in h or "成本" in h), None)
        if None not in (ci_wh, ci_sku, ci_qty, ci_amt, ci_cogs) and len({ci_wh, ci_sku, ci_qty, ci_amt, ci_cogs}) == 5:
            col_map = {"wh": ci_wh, "sku": ci_sku, "qty": ci_qty, "amt": ci_amt, "cogs": ci_cogs}
            data_start = ri + 1
            break

    if col_map is None:
        res.add("header", False, "找不到完整的 5 列表头（仓库,SKU,期末数量,期末金额,本月销售成本）")
        return res.to_dict()
    res.add("header", True, "")

    def cell(r: list[str], key: str) -> str:
        idx = col_map[key]
        return norm_text(r[idx]) if idx < len(r) else ""

    got_order: list[tuple[str, str]] = []
    got_rows: dict[tuple[str, str], dict] = {}
    dups: list[tuple[str, str]] = []

    for r in rows[data_start:]:
        if not any(x.strip() for x in r):
            continue
        wh = cell(r, "wh")
        sku = cell(r, "sku")
        if any(w in (wh + sku) for w in ("合计", "总计", "汇总", "小计")):
            continue
        if not wh or not sku:
            continue
        pair = (wh, sku)
        if pair in got_rows:
            dups.append(pair)
        got_order.append(pair)
        got_rows[pair] = {
            "end_qty": _int_val(cell(r, "qty")),
            "end_amt": _dec(cell(r, "amt")),
            "cogs": _dec(cell(r, "cogs")),
        }

    missing = sorted(set(exp_map) - set(got_rows))
    extra = sorted(set(got_rows) - set(exp_map))
    res.add("pair_set", not missing and not extra and not dups,
            f"缺少 {missing[:5]}，多余 {extra[:5]}，重复 {dups[:5]}")
    res.add("pair_order", got_order == sorted(exp_map),
            f"未按 (仓库, SKU) 升序排列：got {got_order[:5]}")

    bad_qty: list[str] = []
    bad_amt: list[str] = []
    bad_cogs: list[str] = []

    for pair, exp in exp_map.items():
        g = got_rows.get(pair)
        if g is None:
            continue
        tag = f"{pair[0]}/{pair[1]}"
        if g["end_qty"] is None or g["end_qty"] != exp["end_qty"]:
            bad_qty.append(f"{tag}:{g['end_qty']}!={exp['end_qty']}")
        if g["end_amt"] is None or abs(g["end_amt"] - exp["end_amt"]) > Decimal("0.005"):
            bad_amt.append(f"{tag}:{g['end_amt']}!={exp['end_amt']}")
        if g["cogs"] is None or abs(g["cogs"] - exp["cogs"]) > Decimal("0.005"):
            bad_cogs.append(f"{tag}:{g['cogs']}!={exp['cogs']}")

    res.add("end_qty", not bad_qty and not missing, f"期末数量不符：{bad_qty[:5]}")
    res.add("end_amt", not bad_amt and not missing, f"期末金额不符：{bad_amt[:5]}")
    res.add("cogs", not bad_cogs and not missing, f"本月销售成本不符：{bad_cogs[:5]}")
    return res.to_dict()
