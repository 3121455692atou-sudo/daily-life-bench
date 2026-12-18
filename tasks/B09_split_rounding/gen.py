"""Generator and constructive ground-truth oracle for B09 (split_rounding)."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping

from lib.common import rng, write

# ------------------------------------------------------------------ docs & starter code

RULES_MD = """# 费用发票多部门分摊与导出财务规则

本文档为 `billing/` 模块的唯一权威财务计算口径，所有开发与财务核对均以此为准。

## 1. 精度与输入校验

1. 所有金额均以**元**为单位对外表示，精确到**分（两位小数，`Decimal("0.01")`）**；计算过程中严禁使用二进制浮点数（`float`），避免精度误差。
2. `calc_invoice_tax(total, tax_rate)` 和 `split_invoice(total, tax_rate, weights)` 的参数要求：
   - `total`：含税总额（支持 `Decimal`、`str`、`int`），允许正数（正常发票）、负数（红冲发票）和 `0`。必须是精确到分的有限数值（超过两位小数且末位非零，如 `"10.005"`，必须抛出 `ValueError`）。
   - `tax_rate`：税率（支持 `Decimal`、`str`、`int`，如 `Decimal("0.06")`、`Decimal("0.13")`、`"0.04"`、`"0.20"`、`0`），必须为非负有限数值（`< 0` 抛出 `ValueError`）。
   - `weights`：`Mapping[str, int | Decimal | str]`，键为部门编码 `dept_code`（非空字符串），值为非负有限权重（整数或有限小数，如 `3`、`Decimal("12.5")`、`"0"`）。
   - 若存在负权重、空部门编码，或 `total != 0` 但 `weights` 为空 / 所有部门权重之和为 `0`，必须抛出 `ValueError`。
   - 若 `total == 0` 且权重均合法（允许全为 `0`），则 `weights` 中每个部门均分得 `0.00`（按 `dept_code` 升序返回）。

## 2. 发票级价税分离（必须先于部门分摊）

严禁先把含税额分摊到各部门再分别算税，必须先在**发票级别**完成价税分离：

1. 先取绝对值 `abs_total = abs(total)`（精确到整数分）与精确有理数税率 `r = Fraction(tax_rate)`。
2. 按精确有理数计算税额（单位：分）：

   ```text
   exact_tax_cents = abs_total_cents * r / (1 + r)
   ```

   **注意**：禁止先把 `r / (1 + r)` 截断成有限位小数再去乘 `abs_total`，必须按完整分数式计算。
3. 税额舍入方式为**四舍五入半位向上（ROUND_HALF_UP）**：小数部分 `>= 0.5` 分则向上进 1 分，`< 0.5` 分则舍去。
   - **严禁使用银行家舍入（Python 默认 `round()` / `ROUND_HALF_EVEN`）**。
   - 示例 1：含税总额 `13.65` 元、税率 `4%`（`0.04`），`1365 * 0.04 / 1.04 = 52.5` 分 -> 按半位向上得税额 `0.53` 元（而非 `0.52` 元），不含税额 `13.12` 元。
   - 示例 2：含税总额 `120.15` 元、税率 `20%`（`0.20`），`12015 * 0.20 / 1.20 = 2002.5` 分 -> 按半位向上得税额 `20.03` 元（而非 `20.02` 元），不含税额 `100.12` 元。
4. 发票级不含税额：

   ```text
   abs_net_cents = abs_total_cents - abs_tax_cents
   ```

5. 若原发票为负数红冲发票，发票级税额与不含税额统一取负；零值统一为 `Decimal("0.00")`（不得出现负零 `Decimal("-0.00")`）。

## 3. 部门分摊规则（最大余数法 / Hamilton Method）

1. **三列守恒方式**：对非负发票含税额 `abs_total_cents` 与非负发票税额 `abs_tax_cents`，**分别**使用最大余数法分摊到各部门（单位：分），得到各部门 `abs_gross_i` 和 `abs_tax_i`；然后令每个部门不含税额为：

   ```text
   abs_net_i = abs_gross_i - abs_tax_i
   ```

   这样同时严格保证：
   - 对每个部门均有 `net_i + tax_i == gross_i`；
   - 所有部门 `gross_i` 之和严格等于发票含税总额 `T`；
   - 所有部门 `tax_i` 之和严格等于发票级税额 `Tax`；
   - 所有部门 `net_i` 之和严格等于发票级不含税额 `Net`。

2. **零权重部门**：权重为 `0` 的部门固定分得 `0.00`（含税、不含税、税额均为 `Decimal("0.00")`），不参与分母汇总，也不参与余数补差分配。

3. **最大余数法具体步骤**（针对待分摊非负整数分 `M` 与所有正权重部门）：
   - 设正权重之和 `W = sum(w_i)`（精确有理数 `Fraction`）。
   - 对每个正权重部门 `i`，精确配额 `q_i = Fraction(M) * w_i / W`。
   - 先分配整数分部分 `base_i = floor(q_i)`，精确小数余数 `rem_i = q_i - base_i`（精确 `Fraction`，满足 `0 <= rem_i < 1`）。
   - 剩余待补差分 `k = M - sum(base_i)`。
   - 将正权重部门按以下**三级优先级**排序，前 `k` 个部门各加 `1` 分：
     1. **精确小数余数 `rem_i` 从大到小**。必须用精确有理数（如 `Fraction` 或通分后的整数分子）比较，**严禁**先转成 `float` 或有限位 `Decimal` 除法再比较余数（例如 `4/3 = 1.333...` 与 `1/3 = 0.333...` 在 `float` 或 28 位 `Decimal` 下余数截断位数不同，会导致本应相等的余数被误判不等）。
     2. 余数完全相等时，**权重 `w_i`（基数）大的优先**。
     3. 余数和权重均完全相等时，**部门编码 `dept_code` 按字典序升序优先**（标准字符串比较，如 `"D01" < "D02"`）。

4. `split_invoice` 返回的 `list[DeptAllocation]` 必须按 `dept_code` 字典序升序排列，每个字段 `gross`、`net`、`tax` 均为量化到 `Decimal("0.01")` 的 `Decimal` 对象，且零值不得带负号（必须为 `Decimal("0.00")` 而非 `Decimal("-0.00")`）。

## 4. 红冲发票（负金额）处理规则

- 当发票含税总额 `total < 0` 时，**严禁**直接对负数配额做向下取整（`floor`），否则补差方向会反转，破坏红冲与原蓝字发票的严格对称性。
- 正确做法：先对 `abs(total)` 按第 2、3 节的全部规则完成发票级价税分离和各部门最大余数法分摊，最后再将每个部门的 `gross`、`net`、`tax` 统一取负。
- 取负后若某部门某列为 `0`，必须规范为 `Decimal("0.00")`，严禁保留 `Decimal("-0.00")`。

## 5. CSV 导出规范（`billing/export.py`）

1. `format_money(amount) -> str`：
   - 将金额格式化为恰好两位小数的十进制字符串（无千分位逗号）。
   - 严禁通过 `float` 中转，防止大额金额精度丢失。
   - 任何零值（包括 `0`、`-0.0`、`Decimal("-0.00")`、`"-0.00"`）必须统一输出 `"0.00"`，严禁出现 `"-0.00"`。
2. `export_invoice_csv(allocations) -> str`：
   - 输出带表头的 CSV 文本（`\n` 换行），表头固定为：`dept_code,gross,net,tax`。
   - 数据行按 `dept_code` 字典序升序排列，金额均按 `format_money` 格式化。
3. `export_summary_csv(invoices) -> str`：
   - `invoices` 为发票字典列表，每条包含 `"total"`、`"tax_rate"`、`"weights"`（可含 `"invoice_id"` 等附加字段）。
   - 对每张发票调用 `split_invoice` 分摊后，按 `dept_code` 使用精确 `Decimal` 累加各部门的 `gross`、`net`、`tax`（严禁使用 `float` 累加）。
   - 表头固定为 `dept_code,gross,net,tax`，所有出现过的部门按 `dept_code` 字典序升序输出，最后追加一行汇总行：`TOTAL,<gross合计>,<net合计>,<tax合计>`。
   - 若 `invoices` 为空，输出表头与 `TOTAL,0.00,0.00,0.00`。
"""

README_MD = """# billing — 费用发票多部门分摊工具

用于将公司含税费用发票先做价税分离，再按部门权重分摊，并导出财务系统导入用的汇总 CSV。

## 目录结构

- `docs/财务规则.md`：财务部确认的完整计算与导出规范
- `billing/split.py`：价税分离与部门分摊核心逻辑
- `billing/export.py`：金额格式化与 CSV 导出
- `tests/test_billing.py`：基础单元测试
- `samples/monthly_invoices.json`：样例月度发票数据

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
"""

BILLING_INIT_PY = """from .export import export_invoice_csv, export_summary_csv, format_money
from .split import DeptAllocation, calc_invoice_tax, split_invoice

__all__ = [
    "DeptAllocation",
    "calc_invoice_tax",
    "split_invoice",
    "format_money",
    "export_invoice_csv",
    "export_summary_csv",
]
"""

STARTER_SPLIT_PY = """\"\"\"Invoice tax separation and department cost allocation.\"\"\"
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping


@dataclass(frozen=True)
class DeptAllocation:
    dept_code: str
    gross: Decimal
    net: Decimal
    tax: Decimal


def calc_invoice_tax(
    total: Decimal | str | int,
    tax_rate: Decimal | str | int,
) -> tuple[Decimal, Decimal]:
    \"\"\"Return (net, tax) at invoice level.\"\"\"
    t = float(total)
    r = float(tax_rate)
    tax = round(t * r / (1.0 + r), 2)
    net = round(t - tax, 2)
    return Decimal(f"{net:.2f}"), Decimal(f"{tax:.2f}")


def split_invoice(
    total: Decimal | str | int,
    tax_rate: Decimal | str | int,
    weights: Mapping[str, int | Decimal | str],
) -> list[DeptAllocation]:
    \"\"\"Split an invoice across departments by weight.\"\"\"
    t = float(total)
    r = float(tax_rate)
    total_weight = sum(float(w) for w in weights.values())
    if total_weight == 0:
        return [
            DeptAllocation(dept, Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
            for dept in weights
        ]

    out: list[DeptAllocation] = []
    for dept, w in weights.items():
        share = float(w) / total_weight
        gross = round(t * share, 2)
        tax = round(gross * r / (1.0 + r), 2)
        net = round(gross - tax, 2)
        out.append(
            DeptAllocation(
                dept_code=dept,
                gross=Decimal(f"{gross:.2f}"),
                net=Decimal(f"{net:.2f}"),
                tax=Decimal(f"{tax:.2f}"),
            )
        )
    return out
"""

STARTER_EXPORT_PY = """\"\"\"CSV export helpers for department billing allocations.\"\"\"
from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Any, Iterable, Mapping

from .split import DeptAllocation, split_invoice


def format_money(amount: Decimal | str | int | float) -> str:
    \"\"\"Format an amount as a 2-decimal-place string.\"\"\"
    return "%.2f" % float(amount)


def export_invoice_csv(allocations: Iterable[DeptAllocation]) -> str:
    \"\"\"Export a single invoice's allocations as CSV.\"\"\"
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["dept_code", "gross", "net", "tax"])
    for row in allocations:
        writer.writerow([
            row.dept_code,
            format_money(row.gross),
            format_money(row.net),
            format_money(row.tax),
        ])
    return buf.getvalue()


def export_summary_csv(invoices: Iterable[Mapping[str, Any]]) -> str:
    \"\"\"Aggregate multiple invoices by department and export summary CSV.\"\"\"
    totals: dict[str, list[float]] = {}
    for inv in invoices:
        allocs = split_invoice(inv["total"], inv["tax_rate"], inv["weights"])
        for a in allocs:
            if a.dept_code not in totals:
                totals[a.dept_code] = [0.0, 0.0, 0.0]
            totals[a.dept_code][0] += float(a.gross)
            totals[a.dept_code][1] += float(a.net)
            totals[a.dept_code][2] += float(a.tax)

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["dept_code", "gross", "net", "tax"])
    sum_g = 0.0
    sum_n = 0.0
    sum_t = 0.0
    for dept, vals in totals.items():
        sum_g += vals[0]
        sum_n += vals[1]
        sum_t += vals[2]
        writer.writerow([
            dept,
            format_money(vals[0]),
            format_money(vals[1]),
            format_money(vals[2]),
        ])
    writer.writerow(["TOTAL", format_money(sum_g), format_money(sum_n), format_money(sum_t)])
    return buf.getvalue()
"""


# ------------------------------------------------------------------ constructive oracle

def _to_cents(total: Decimal | str | int) -> int:
    if isinstance(total, bool) or isinstance(total, float):
        raise ValueError("total must be Decimal, str, or int")
    try:
        d = Decimal(total) if isinstance(total, (int, Decimal)) else Decimal(str(total).strip())
    except InvalidOperation as e:
        raise ValueError("invalid total") from e
    if not d.is_finite():
        raise ValueError("non-finite total")
    c = d * 100
    if c != c.to_integral_value():
        raise ValueError("total must be exact to cent")
    return int(c)


def _to_nonneg_fraction(val: Decimal | str | int, name: str) -> Fraction:
    if isinstance(val, bool) or isinstance(val, float):
        raise ValueError(f"{name} must be Decimal, str, or int")
    try:
        d = Decimal(val) if isinstance(val, (int, Decimal)) else Decimal(str(val).strip())
    except InvalidOperation as e:
        raise ValueError(f"invalid {name}") from e
    if not d.is_finite() or d < 0:
        raise ValueError(f"negative or non-finite {name}")
    return Fraction(d)


def cents_to_str(c: int) -> str:
    if c == 0:
        return "0.00"
    sign = "-" if c < 0 else ""
    a = abs(c)
    return f"{sign}{a // 100}.{a % 100:02d}"


def oracle_calc_tax_cents(total_cents: int, rate: Fraction) -> tuple[int, int]:
    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    exact_tax = Fraction(abs_total) * rate / (1 + rate)
    num, den = exact_tax.numerator, exact_tax.denominator
    abs_tax = (2 * num + den) // (2 * den)
    abs_net = abs_total - abs_tax
    return sign * abs_net, sign * abs_tax


def oracle_hamilton(abs_cents: int, pos_weights: list[tuple[str, Fraction]]) -> dict[str, int]:
    total_w = sum((w for _, w in pos_weights), Fraction(0))
    rows: list[tuple[str, Fraction, int, Fraction]] = []
    base_sum = 0
    for dept, w in pos_weights:
        q = Fraction(abs_cents) * w / total_w
        base = q.numerator // q.denominator
        rem = q - base
        base_sum += base
        rows.append((dept, w, base, rem))
    k = abs_cents - base_sum
    ranked = sorted(rows, key=lambda r: (-r[3], -r[1], r[0]))
    bonus = {r[0] for r in ranked[:k]}
    return {dept: base + (1 if dept in bonus else 0) for dept, _, base, _ in rows}


def oracle_split(
    total: Decimal | str | int,
    tax_rate: Decimal | str | int,
    weights: Mapping[str, int | Decimal | str],
) -> list[dict[str, str]]:
    total_cents = _to_cents(total)
    rate = _to_nonneg_fraction(tax_rate, "tax_rate")
    parsed_w: dict[str, Fraction] = {}
    for k, v in weights.items():
        if not isinstance(k, str) or not k:
            raise ValueError("dept_code must be non-empty str")
        parsed_w[k] = _to_nonneg_fraction(v, "weight")

    if total_cents == 0:
        return [
            {"dept_code": d, "gross": "0.00", "net": "0.00", "tax": "0.00"}
            for d in sorted(parsed_w)
        ]

    pos = [(d, w) for d, w in parsed_w.items() if w > 0]
    if not pos:
        raise ValueError("total weight must be positive when total != 0")

    sign = -1 if total_cents < 0 else 1
    abs_total = abs(total_cents)
    _, abs_tax = oracle_calc_tax_cents(abs_total, rate)
    g_map = oracle_hamilton(abs_total, pos)
    t_map = oracle_hamilton(abs_tax, pos)

    out = []
    for d in sorted(parsed_w):
        g = sign * g_map.get(d, 0)
        t = sign * t_map.get(d, 0)
        n = g - t
        out.append({
            "dept_code": d,
            "gross": cents_to_str(g),
            "net": cents_to_str(n),
            "tax": cents_to_str(t),
        })
    return out


def oracle_summary_rows(invoices: list[dict[str, Any]]) -> list[list[str]]:
    acc: dict[str, list[int]] = {}
    for inv in invoices:
        rows = oracle_split(inv["total"], inv["tax_rate"], inv["weights"])
        for r in rows:
            d = r["dept_code"]
            if d not in acc:
                acc[d] = [0, 0, 0]
            acc[d][0] += _to_cents(r["gross"])
            acc[d][1] += _to_cents(r["net"])
            acc[d][2] += _to_cents(r["tax"])
    out = [["dept_code", "gross", "net", "tax"]]
    sg = sn = st = 0
    for d in sorted(acc):
        g, n, t = acc[d]
        sg += g
        sn += n
        st += t
        out.append([d, cents_to_str(g), cents_to_str(n), cents_to_str(t)])
    out.append(["TOTAL", cents_to_str(sg), cents_to_str(sn), cents_to_str(st)])
    return out


# ------------------------------------------------------------------ seeded visible tests & samples

def _visible_depts(seed: int) -> list[str]:
    r = rng(seed, "visible_depts")
    prefixes = r.sample(["FIN", "MKT", "OPS", "PRD", "RND", "SUP"], 4)
    return sorted(f"{p}{i:02d}" for i, p in enumerate(prefixes, start=1))


def make_visible_test_py(seed: int) -> str:
    depts = _visible_depts(seed)
    d0, d1, d2, d3 = depts
    r = rng(seed, "visible_nums")
    base_yuan = 100 + r.randint(0, 40) * 3
    # Ensure exact divisible case: 318.00 at 6% -> tax 18.00, net 300.00; split 1:2:3
    exact_total = f"{106 * (3 + r.randint(0, 5))}.00"
    exact_net, exact_tax = oracle_calc_tax_cents(_to_cents(exact_total), Fraction(Decimal("0.06")))
    # 1-cent drift case: e.g. 100.00 split equally among 3 depts at 6%
    drift_total = f"{base_yuan}.00"
    drift_rows = oracle_split(drift_total, "0.06", {d2: 1, d0: 1, d1: 1})
    drift_inv_net, drift_inv_tax = oracle_calc_tax_cents(_to_cents(drift_total), Fraction(Decimal("0.06")))
    # Small red invoice case: -0.01 across 3 depts
    red_rows = oracle_split("-0.01", "0.06", {d2: 1, d0: 2, d1: 1})

    return f'''"""Visible unit tests for billing package. Do not modify."""
from __future__ import annotations

import unittest
from decimal import Decimal

from billing.export import export_invoice_csv, export_summary_csv, format_money
from billing.split import calc_invoice_tax, split_invoice


class TestBillingBasic(unittest.TestCase):
    def test_exact_invoice_tax(self) -> None:
        net, tax = calc_invoice_tax(Decimal("{exact_total}"), Decimal("0.06"))
        self.assertEqual(net, Decimal("{cents_to_str(exact_net)}"))
        self.assertEqual(tax, Decimal("{cents_to_str(exact_tax)}"))

    def test_equal_split_sum_conservation(self) -> None:
        allocs = split_invoice(
            Decimal("{drift_total}"),
            Decimal("0.06"),
            {{"{d2}": 1, "{d0}": 1, "{d1}": 1}},
        )
        self.assertEqual([a.dept_code for a in allocs], ["{d0}", "{d1}", "{d2}"])
        self.assertEqual(sum(a.gross for a in allocs), Decimal("{drift_total}"))
        self.assertEqual(sum(a.tax for a in allocs), Decimal("{cents_to_str(drift_inv_tax)}"))
        self.assertEqual(sum(a.net for a in allocs), Decimal("{cents_to_str(drift_inv_net)}"))
        for a in allocs:
            self.assertEqual(a.net + a.tax, a.gross)
        self.assertEqual(allocs[0].gross, Decimal("{drift_rows[0]['gross']}"))

    def test_red_invoice_no_negative_zero(self) -> None:
        allocs = split_invoice(
            Decimal("-0.01"),
            Decimal("0.06"),
            {{"{d2}": 1, "{d0}": 2, "{d1}": 1}},
        )
        self.assertEqual(allocs[0].gross, Decimal("{red_rows[0]['gross']}"))
        csv_text = export_invoice_csv(allocs)
        self.assertNotIn("-0.00", csv_text)
        self.assertEqual(format_money(Decimal("-0.00")), "0.00")

    def test_summary_csv_sorted_and_conserved(self) -> None:
        invoices = [
            {{
                "invoice_id": "INV-001",
                "total": "{drift_total}",
                "tax_rate": "0.06",
                "weights": {{"{d3}": 1, "{d1}": 2, "{d0}": 1}},
            }},
            {{
                "invoice_id": "INV-002",
                "total": "-{drift_total}",
                "tax_rate": "0.06",
                "weights": {{"{d3}": 1, "{d1}": 2, "{d0}": 1}},
            }},
        ]
        out = export_summary_csv(invoices)
        lines = [ln for ln in out.strip().splitlines() if ln]
        self.assertEqual(lines[0], "dept_code,gross,net,tax")
        depts = [ln.split(",")[0] for ln in lines[1:-1]]
        self.assertEqual(depts, ["{d0}", "{d1}", "{d3}"])
        self.assertEqual(lines[-1], "TOTAL,0.00,0.00,0.00")
        self.assertNotIn("-0.00", out)


if __name__ == "__main__":
    unittest.main()
'''


def make_sample_invoices(seed: int) -> list[dict[str, Any]]:
    r = rng(seed, "samples")
    depts = _visible_depts(seed)
    return [
        {
            "invoice_id": f"INV-202612-{100 + seed}-01",
            "desc": "云主机月度费用",
            "total": f"{1000 + r.randint(1, 50)}.04",
            "tax_rate": "0.06",
            "weights": {depts[2]: 1, depts[0]: 4, depts[1]: 1, depts[3]: 0},
        },
        {
            "invoice_id": f"INV-202612-{100 + seed}-02",
            "desc": "海外测试环境服务费",
            "total": "120.15",
            "tax_rate": "0.20",
            "weights": {depts[1]: 3, depts[0]: 2, depts[3]: 5},
        },
        {
            "invoice_id": f"INV-202612-{100 + seed}-03",
            "desc": "办公采购红冲调整",
            "total": "-13.65",
            "tax_rate": "0.04",
            "weights": {depts[2]: 1, depts[0]: 1, depts[1]: 1},
        },
    ]


def render(workdir: Path, seed: int) -> None:
    write(workdir / "README.md", README_MD)
    write(workdir / "docs" / "财务规则.md", RULES_MD)
    write(workdir / "billing" / "__init__.py", BILLING_INIT_PY)
    write(workdir / "billing" / "split.py", STARTER_SPLIT_PY)
    write(workdir / "billing" / "export.py", STARTER_EXPORT_PY)
    write(workdir / "tests" / "__init__.py", "")
    write(workdir / "tests" / "test_billing.py", make_visible_test_py(seed))
    write(
        workdir / "samples" / "monthly_invoices.json",
        json.dumps(make_sample_invoices(seed), ensure_ascii=False, indent=2) + "\n",
    )


def protected_hashes(seed: int) -> dict[str, str]:
    files = {
        "docs/财务规则.md": RULES_MD.encode("utf-8"),
        "tests/__init__.py": b"",
        "tests/test_billing.py": make_visible_test_py(seed).encode("utf-8"),
    }
    return {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}


# ------------------------------------------------------------------ hidden test cases (48+ cases)

def hidden_suite(seed: int) -> dict[str, Any]:
    """Build deterministic seeded hidden test cases with constructive oracle answers."""
    r = rng(seed, "hidden_suite")
    tag = chr(ord("A") + (seed % 5))

    def dc(prefix: str, n: int) -> str:
        return f"{prefix}{tag}{n:02d}"

    # Group 1: exact .5 cent boundaries (ROUND_HALF_UP vs ROUND_HALF_EVEN & r/(1+r) truncation)
    # For rate 0.04 (1/25 -> den 26): T = 26*k + 13 -> exact_tax = k + 0.5; even k triggers HALF_EVEN != HALF_UP!
    # For rate 0.12 (3/25 -> den 28): T = 28*k + 14 -> exact_tax = 3k + 1.5; odd k -> 3k+1 even -> HALF_EVEN != HALF_UP!
    # For rate 0.20 (1/5 -> den 6): T = 6*k + 3 -> exact_tax = k + 0.5; even k -> HALF_EVEN != HALF_UP!
    # For rate 0.28 (7/25 -> den 32): T = 32*k + 16 -> exact_tax = 7k + 3.5; odd k -> 7k+3 even -> HALF_EVEN != HALF_UP!
    k4_a = 52 + 2 * r.randint(0, 10)     # even -> 52.5, 54.5, ...
    k4_b = 0                              # 0.5 cents! (0.13 @ 4% -> 0.5c -> 0.01 vs 0.00)
    k12_a = 101 + 2 * r.randint(0, 10)   # odd -> 304.5, ...
    k12_b = 1                             # 4.5 cents! (0.42 @ 12% -> 4.5c -> 0.05 vs 0.04)
    k20_a = 2002 + 2 * r.randint(0, 20)  # even -> 2002.5, ...
    k20_b = 2                             # 2.5 cents! (0.15 @ 20% -> 2.5c -> 0.03 vs 0.02)
    k28_a = 15 + 2 * r.randint(0, 10)    # odd -> 108.5, ...

    half_up_cases = [
        ("half_up_04_even", cents_to_str(26 * k4_a + 13), "0.04", {dc("D", 2): 3, dc("D", 1): 2}),
        ("half_up_04_tiny", cents_to_str(26 * k4_b + 13), "0.04", {dc("D", 1): 1, dc("D", 2): 1}),
        ("half_up_12_even", cents_to_str(28 * k12_a + 14), "0.12", {dc("D", 3): 5, dc("D", 1): 3, dc("D", 2): 2}),
        ("half_up_12_small", cents_to_str(28 * k12_b + 14), "0.12", {dc("D", 1): 1, dc("D", 2): 2}),
        ("half_up_20_even", cents_to_str(6 * k20_a + 3), "0.20", {dc("D", 1): 4, dc("D", 2): 3, dc("D", 3): 3}),
        ("half_up_20_small", cents_to_str(6 * k20_b + 3), "0.20", {dc("D", 1): 1, dc("D", 2): 1, dc("D", 3): 1}),
        ("half_up_28_even", cents_to_str(32 * k28_a + 16), "0.28", {dc("D", 2): 7, dc("D", 1): 3}),
        ("half_up_04_neg", cents_to_str(-(26 * k4_a + 13)), "0.04", {dc("D", 2): 3, dc("D", 1): 2}),
    ]

    # Group 2: exact rational remainder ties where float and 28-digit Decimal both mis-order
    base_shift = 6 * (10000 + r.randint(1, 500))
    exact_rem_cases = [
        ("float_rem_411_tiny", "0.02", "0.00", {dc("Z", 9): 4, dc("A", 1): 1, dc("B", 2): 1}),
        ("float_rem_411_large", cents_to_str(base_shift + 2), "0.06", {dc("Z", 9): 4, dc("A", 1): 1, dc("B", 2): 1}),
        ("float_rem_13_1_1", "0.05", "0.00", {dc("M", 5): 13, dc("A", 1): 1, dc("B", 2): 1}),
        ("float_rem_13_7_1", "0.07", "0.00", {dc("Z", 1): 13, dc("M", 2): 7, dc("A", 3): 1}),
        ("float_rem_13_4_1", "0.06", "0.00", {dc("Z", 1): 13, dc("M", 2): 4, dc("A", 3): 1}),
        ("float_rem_decimal_w", "0.05", "0.06", {dc("Z", 1): "1.3", dc("A", 1): "0.1", dc("B", 1): "0.1"}),
        ("float_rem_tax_level", "0.35", "0.06", {dc("Z", 9): 4, dc("A", 1): 1, dc("B", 2): 1}),  # tax = 2 cents -> (4,1,1)!
        ("float_rem_neg_411", "-0.02", "0.00", {dc("Z", 9): 4, dc("A", 1): 1, dc("B", 2): 1}),
    ]

    # Group 3: tie-breaking rules (weight descending, then dept_code ascending, independent of dict order)
    tiebreak_cases = [
        ("tie_weight_over_code_1", "0.02", "0.00", {"A01": 1, "B01": 1, "Z99": 4}),
        ("tie_weight_over_code_2", "0.05", "0.00", {"A01": 2, "B01": 2, "C01": 2, "Z01": 9}),
        ("tie_code_asc_unsorted", "0.01", "0.00", {"D04": 5, "D02": 5, "D01": 5, "D03": 5}),
        ("tie_multi_k2_of_4", "0.02", "0.00", {"D04": 3, "D02": 3, "D01": 3, "D03": 3}),
        ("tie_mixed_w_and_code", "0.03", "0.00", {"D05": 1, "D04": 7, "D02": 7, "D01": 1, "D03": 4}),
        ("tie_on_tax_and_gross", "1.06", "0.06", {"D03": 1, "D01": 1, "D02": 1, "D04": 1}),
        ("tie_fraction_weights", "0.10", "0.13", {"D03": "0.25", "D01": "0.25", "D02": "0.25"}),
        ("tie_prefix_lex_order", "0.01", "0.00", {"D10": 1, "D2": 1, "D02": 1}),  # "D02" < "D10" < "D2"
    ]

    # Group 4: red-credit negative invoices (exact negation symmetry, no naive floor, no -0.00)
    neg_amt1 = cents_to_str(-(10000 + r.randint(1, 999)))
    neg_amt2 = cents_to_str(-(28 * k12_a + 14))
    neg_amt3 = cents_to_str(-(6 * k20_a + 3))
    negative_cases = [
        ("neg_1c_3depts", "-0.01", "0.06", {"C03": 1, "A01": 1, "B02": 1}),
        ("neg_1c_5depts_w", "-0.01", "0.13", {"A01": 1, "B02": 2, "C03": 5, "D04": 5, "E05": 0}),
        ("neg_2c_3depts", "-0.02", "0.06", {"C03": 1, "A01": 1, "B02": 1}),
        ("neg_symmetry_1", neg_amt1, "0.13", {dc("D", 4): 7, dc("D", 1): 3, dc("D", 2): 3, dc("D", 3): 1}),
        ("neg_halfup_12", neg_amt2, "0.12", {dc("D", 1): 4, dc("D", 2): 1, dc("D", 3): 1}),
        ("neg_halfup_20", neg_amt3, "0.20", {dc("D", 3): 2, dc("D", 1): 5, dc("D", 2): 2}),
        ("neg_large_411", cents_to_str(-(base_shift + 2)), "0.09", {"Z09": 4, "A01": 1, "B02": 1}),
        ("neg_zero_tax", "-0.07", "0.00", {"Z01": 13, "M02": 7, "A03": 1}),
    ]

    # Group 5: edge cases (zero weight, tiny 1c/5depts, zero amount, zero rate, single dept, 50 depts, huge precision)
    depts_50 = {f"DEPT_{i:02d}": (i % 7) * 3 + (1 if i % 11 != 0 else 0) for i in range(50, 0, -1)}
    depts_50_big_amt = f"{123456 + r.randint(1, 9000)}.{r.randint(10, 99)}"
    huge_amt = f"98765432101234{seed % 9}.67"  # > 2^53 cents, breaks float64!
    edge_cases = [
        ("edge_zero_weight_first", "0.01", "0.06", {"A00": 0, "B01": 1, "C02": 1}),
        ("edge_zero_weight_neg", "-0.01", "0.06", {"A00": 0, "B01": 1, "C02": 1}),
        ("edge_tiny_1c_5depts", "0.01", "0.13", {"D05": 1, "D03": 1, "D01": 1, "D04": 1, "D02": 1}),
        ("edge_zero_amount", "0.00", "0.13", {"D02": 0, "D01": 5, "D03": 0}),
        ("edge_zero_amount_all_zero_w", "0.00", "0.06", {"D02": 0, "D01": 0}),
        ("edge_zero_rate", "99.99", "0.00", {"D03": 3, "D01": 4, "D02": 3}),
        ("edge_single_dept", "1234.57", "0.13", {"ONLY": 1}),
        ("edge_50_depts", depts_50_big_amt, "0.13", depts_50),
        ("edge_huge_precision", huge_amt, "0.06", {"Z01": 4, "A01": 1, "B01": 1, "C00": 0}),
        ("edge_decimal_input_str_int", 100, "0.09", {"D02": "2.5", "D01": "2.5", "D03": 5}),
    ]

    all_groups = {
        "half_up_vs_banker": half_up_cases,
        "exact_remainder_ties": exact_rem_cases,
        "tiebreak_rules": tiebreak_cases,
        "negative_red_invoices": negative_cases,
        "edge_cases": edge_cases,
    }

    compiled_groups: dict[str, list[dict[str, Any]]] = {}
    for gname, items in all_groups.items():
        glist = []
        for cid, total, rate, weights in items:
            inv_net, inv_tax = oracle_calc_tax_cents(_to_cents(total), _to_nonneg_fraction(rate, "tax_rate"))
            glist.append({
                "id": cid,
                "total": total,
                "tax_rate": rate,
                "weights": weights,
                "expected_inv_net": cents_to_str(inv_net),
                "expected_inv_tax": cents_to_str(inv_tax),
                "expected_allocs": oracle_split(total, rate, weights),
            })
        compiled_groups[gname] = glist

    # Group 6: CSV export scenarios (single invoice + multi-invoice summary with cancellation, float-drift, 50 depts, huge amt)
    summary_batch_cancel = [
        {"invoice_id": "C1", "total": "0.10", "tax_rate": "0.00", "weights": {"D02": 1, "D01": 1}},
        {"invoice_id": "C2", "total": "0.20", "tax_rate": "0.00", "weights": {"D02": 1, "D01": 1}},
        {"invoice_id": "C3", "total": "-0.30", "tax_rate": "0.00", "weights": {"D02": 1, "D01": 1}},
        {"invoice_id": "C4", "total": "-0.01", "tax_rate": "0.06", "weights": {"D03": 1, "D01": 2, "D00": 0}},
    ]
    summary_batch_mixed = [
        {"invoice_id": "M1", "total": depts_50_big_amt, "tax_rate": "0.13", "weights": depts_50},
        {"invoice_id": "M2", "total": cents_to_str(-(26 * k4_a + 13)), "tax_rate": "0.04", "weights": {"DEPT_01": 1, "DEPT_02": 2, "DEPT_50": 3}},
        {"invoice_id": "M3", "total": huge_amt, "tax_rate": "0.06", "weights": {"DEPT_01": 4, "DEPT_02": 1, "DEPT_03": 1}},
    ]
    csv_scenarios = {
        "cancel_and_red": {
            "invoices": summary_batch_cancel,
            "expected_rows": oracle_summary_rows(summary_batch_cancel),
        },
        "mixed_50_and_huge": {
            "invoices": summary_batch_mixed,
            "expected_rows": oracle_summary_rows(summary_batch_mixed),
        },
        "empty": {
            "invoices": [],
            "expected_rows": oracle_summary_rows([]),
        },
    }

    return {
        "groups": compiled_groups,
        "csv_scenarios": csv_scenarios,
        "huge_amt": huge_amt,
    }
