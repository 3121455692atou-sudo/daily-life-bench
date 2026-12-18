"""Constructive generator and ground truth for X10_clean_env_pipeline_mystery."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import statistics
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from lib.common import rng, write

REGIONS = ["EAST", "NORTH", "SOUTH", "WEST"]


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _compute_expected(
    exports_csv: dict[str, str],
    customers_rows: list[dict[str, str]],
    prod_settings: dict[str, Any],
    assets: dict[str, str],
) -> dict[str, Any]:
    """Constructively compute exact summary.csv rows, bytes, sha256, and manifest."""
    cust_by_id = {c["customer_id"]: c for c in customers_rows}
    valid_statuses = set(prod_settings["valid_statuses"])
    min_amt = Decimal(str(prod_settings["min_amount_yuan"]))
    tax_rate = Decimal(str(prod_settings["tax_rate"]))
    rates = {k: Decimal(str(v)) for k, v in prod_settings["currency_rates"].items()}

    by_region: dict[str, list[Decimal]] = {}
    total_orders = 0

    for fname in sorted(exports_csv.keys()):
        reader = csv.DictReader(io.StringIO(exports_csv[fname]))
        for row in reader:
            st = row["status"].strip().upper()
            if st not in valid_statuses:
                continue
            amt = _q2(Decimal(row["amount"].strip()) * rates[row["currency"].strip().upper()])
            if amt < min_amt:
                continue
            cid = row["customer_id"].strip()
            cust = cust_by_id.get(cid)
            if cust is None:
                continue
            reg = cust["region"]
            by_region.setdefault(reg, []).append(amt)
            total_orders += 1

    summary_rows: list[dict[str, str]] = []
    total_gross = Decimal("0.00")
    total_net = Decimal("0.00")

    for reg in sorted(by_region.keys()):
        amts = by_region[reg]
        gross = _q2(sum(amts, Decimal("0.00")))
        tax = _q2(gross * tax_rate)
        net = _q2(gross - tax)
        med = _q2(Decimal(str(statistics.median(amts))))
        total_gross += gross
        total_net += net
        summary_rows.append({
            "region": reg,
            "order_count": str(len(amts)),
            "gross_yuan": f"{gross:.2f}",
            "tax_yuan": f"{tax:.2f}",
            "net_yuan": f"{net:.2f}",
            "median_order_yuan": f"{med:.2f}",
        })

    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["region", "order_count", "gross_yuan", "tax_yuan", "net_yuan", "median_order_yuan"],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(summary_rows)
    summary_text = buf.getvalue()
    summary_sha = hashlib.sha256(summary_text.encode("utf-8")).hexdigest()

    manifest = {
        "release_channel": prod_settings["release_channel"],
        "total_orders": total_orders,
        "total_gross_yuan": f"{_q2(total_gross):.2f}",
        "total_net_yuan": f"{_q2(total_net):.2f}",
        "regions": sorted(by_region.keys()),
        "summary_sha256": summary_sha,
        "asset_files": sorted(assets.keys()),
    }

    return {
        "summary_rows": summary_rows,
        "summary_text": summary_text,
        "summary_sha256": summary_sha,
        "manifest": manifest,
    }


def generate_scenario(seed: int) -> dict[str, Any]:
    """Deterministically generate main data, configs, assets, and hidden regression specs."""
    r = rng(seed, "X10_scenario")

    year_month = f"2026-{(seed % 9) + 1:02d}"
    prod_settings = {
        "release_channel": f"prod-cn-{year_month}-r{(seed % 5) + 1}",
        "min_amount_yuan": 50.0,
        "valid_statuses": ["PAID", "SETTLED"],
        "tax_rate": "0.06",
        "currency_rates": {
            "CNY": "1.00",
            "USD": f"{7.10 + (seed % 7) * 0.05:.2f}",
        },
    }
    legacy_settings = {
        "release_channel": "legacy-2025-deprecated",
        "min_amount_yuan": 200.0,
        "valid_statuses": ["PAID"],
        "tax_rate": "0.13",
        "currency_rates": {
            "CNY": "1.00",
            "USD": "6.50",
        },
    }

    # Customers with MIXED-CASE IDs so LC_ALL=C sort vs sort -f triggers silent join row drops!
    # Put them in case-insensitive alphabetical order (C01, c02, C03, c04, ...) in customers.csv
    cust_specs = [
        ("C01", "星岚科技", "EAST", "VIP"),
        ("c02", "云帆贸易", "SOUTH", "STD"),
        ("C03", "晨曦机电", "NORTH", "VIP"),
        ("c04", "海岳物流", "WEST", "STD"),
        ("C05", "青禾百货", "EAST", "STD"),
        ("c06", "远航食品", "SOUTH", "VIP"),
        ("C07", "明朗服饰", "NORTH", "STD"),
        ("c08", "川泽建材", "WEST", "VIP"),
        ("C09", "锦程数码", "EAST", "VIP"),
        ("c10", "润达化工", "SOUTH", "STD"),
        ("C11", "华泰医疗", "NORTH", "VIP"),
        ("c12", "瑞丰农贸", "WEST", "STD"),
    ]
    customers_rows = [
        {"customer_id": cid, "customer_name": cname, "region": reg, "tier": tier}
        for cid, cname, reg, tier in cust_specs
    ]

    # Build 3 export CSVs with spaces, brackets, and '&' in filenames (POSIX glob/word-splitting trap!)
    export_names = [
        f"2026年 [华东华北] 第{(seed % 4) + 1}批 订单.csv",
        f"2026年 [华南 A&B] 汇总.csv",
        f"Q{(seed % 4) + 1} [西部补录] 交易明细.csv",
    ]
    exports_csv: dict[str, str] = {}
    oid_seq = 1000 + seed * 30

    def next_oid() -> str:
        nonlocal oid_seq
        oid_seq += 1
        return f"PL-{oid_seq}"

    for f_idx, fname in enumerate(export_names):
        lines = ["order_id,customer_id,amount,currency,status"]
        # Pick 8 rows per file covering both uppercase & lowercase customer IDs, CNY & USD, valid & invalid
        for j in range(8):
            cid = cust_specs[(f_idx * 4 + j) % len(cust_specs)][0]
            oid = next_oid()
            if j == 6:
                # Cancelled order (filtered out)
                amt = f"{r.randint(150, 900)}.00"
                cur = "CNY"
                st = "CANCELLED"
            elif j == 7:
                # Below min_amount_yuan (filtered out)
                amt = f"{r.randint(10, 40)}.50"
                cur = "CNY"
                st = "PAID"
            elif j % 3 == 0:
                # USD order
                amt = f"{r.randint(25, 180)}.{r.choice(['00', '25', '50', '75'])}"
                cur = "USD"
                st = "SETTLED" if j % 2 == 0 else "PAID"
            else:
                amt = f"{r.randint(120, 1450)}.{r.choice(['00', '20', '50', '80'])}"
                cur = "CNY"
                st = "PAID" if j % 2 == 0 else "SETTLED"
            lines.append(f"{oid},{cid},{amt},{cur},{st}")
        exports_csv[fname] = "\n".join(lines) + "\n"

    # Assets with spaces and brackets in filenames
    assets = {
        f"客户对账说明 [v{(seed % 3) + 2}].txt": (
            f"发布批次：{prod_settings['release_channel']}\n"
            "本说明随月度结算包一起交付给区域财务核对。\n"
        ),
        "区域代码表 [2026 正式].txt": (
            "EAST=华东大区\nNORTH=华北大区\nSOUTH=华南大区\nWEST=西部大区\n"
        ),
    }

    main_expected = _compute_expected(exports_csv, customers_rows, prod_settings, assets)

    # --- Hidden regression test: add a new tricky export CSV + new asset + bump release_channel in prod/settings.json ---
    extra_export_name = f"追加 [特批 A&C] 补单 {seed}.csv"
    extra_export_lines = [
        "order_id,customer_id,amount,currency,status",
        f"PL-HID-{seed}-1,C01,880.00,CNY,PAID",
        f"PL-HID-{seed}-2,c02,120.00,USD,SETTLED",
        f"PL-HID-{seed}-3,C07,430.50,CNY,PAID",
        f"PL-HID-{seed}-4,c08,950.00,CNY,SETTLED",
        f"PL-HID-{seed}-5,C05,30.00,CNY,PAID",       # below min_amount_yuan
        f"PL-HID-{seed}-6,C03,600.00,CNY,CANCELLED", # invalid status
    ]
    extra_export_content = "\n".join(extra_export_lines) + "\n"
    extra_asset_name = f"补充公告 [热更 {seed}].txt"
    extra_asset_content = f"热更批次 {seed} 补充说明\n"

    hidden_prod_settings = dict(prod_settings)
    hidden_prod_settings["release_channel"] = f"prod-cn-hidden-{seed}-verified"

    hidden_exports = dict(exports_csv)
    hidden_exports[extra_export_name] = extra_export_content
    hidden_assets = dict(assets)
    hidden_assets[extra_asset_name] = extra_asset_content

    hidden_expected = _compute_expected(hidden_exports, customers_rows, hidden_prod_settings, hidden_assets)

    # --- Failure injection CSV (invalid amount triggers non-zero exit in step 02, must NOT be swallowed!) ---
    bad_export_name = "故障注入 [坏金额].csv"
    bad_export_content = (
        "order_id,customer_id,amount,currency,status\n"
        "PL-BAD-1,C01,NOT_A_NUMBER,CNY,PAID\n"
    )

    customers_buf = io.StringIO()
    cw = csv.DictWriter(
        customers_buf,
        fieldnames=["customer_id", "customer_name", "region", "tier"],
        lineterminator="\n",
    )
    cw.writeheader()
    cw.writerows(customers_rows)
    customers_csv_text = customers_buf.getvalue()

    return {
        "prod_settings": prod_settings,
        "legacy_settings": legacy_settings,
        "customers_csv": customers_csv_text,
        "exports_csv": exports_csv,
        "assets": assets,
        "main_expected": main_expected,
        "hidden_extra_export": (extra_export_name, extra_export_content),
        "hidden_extra_asset": (extra_asset_name, extra_asset_content),
        "hidden_prod_settings": hidden_prod_settings,
        "hidden_expected": hidden_expected,
        "bad_export": (bad_export_name, bad_export_content),
    }


# ---------------------------------------------------------------- static project files

README_MD = """# 月度报表汇总与发布打包流水线

标准干净环境执行方式（可在任意工作目录下调用）：

```sh
/bin/sh /path/to/repo/pipeline/run_clean.sh
```

目录结构：
- `pipeline/`：干净环境启动器 `run_clean.sh`、主编排脚本 `run_pipeline.sh` 与 6 步处理脚本 `steps/`
- `config/`：运行配置与当前生效配置软链接 `config/active.json`（详见 `config/README.txt`）
- `data/`：客户主数据 `customers.csv`、导出交易 `exports/`、发布素材 `assets/`
- `docs/发布规范.txt`：汇总计算口径与发布包结构规范
- `dist/`：流水线最终输出目录（`summary.csv`、`release_manifest.json`、`bundle.tar.gz`）
- `tests/test_contract.py`：基础契约检查（请勿修改）
"""

CONFIG_README_TXT = """配置目录说明
============
- config/prod/settings.json   当前生产环境正式生效配置（运维会定期直接更新此文件）。
- config/legacy/settings.json 2025 年已停用的旧版配置（仅供参考留档，切勿切回此配置）。
- config/active.json          流水线统一读取的配置入口，必须保持为指向 prod/settings.json 的软链接，
                              不要改成独立复制副本，以确保更新 prod/settings.json 时自动生效。
"""

RELEASE_SPEC_TXT = """月度汇总与发布打包规范
======================

一、订单过滤与金额换算（Step 01 - Step 02）
1. 读取 data/exports/ 下全部 .csv 导出文件（包含文件名中含空格或括号的文件）。
2. 每条订单必须包含 order_id, customer_id, amount, currency, status 五列；
   若遇到空订单号、空客户号、无法解析为数字的 amount 或配置中未定义的 currency，流水线必须报错并立即以非 0 退出码终止，不得静默忽略。
3. 仅保留 status 属于 config/active.json 中 valid_statuses 的订单。
4. 按 config/active.json 中 currency_rates 换算为人民币金额 amount_cny（四舍五入 ROUND_HALF_UP 保留 2 位小数），
   并过滤掉 amount_cny < min_amount_yuan 的极小额测试单。

二、客户关联（Step 03）
1. 将清洗后的有效订单与 data/customers.csv 按 customer_id 精确区分大小写内连接，补齐客户 region 等信息。
2. 关联过程中不得因排序规则不一致漏掉任何已存在于 data/customers.csv 中的有效订单。

三、区域汇总与清单输出（Step 04）
1. 按 region 升序输出 dist/summary.csv（UTF-8 无 BOM，LF 换行），表头固定为：
   region,order_count,gross_yuan,tax_yuan,net_yuan,median_order_yuan
   其中：
   - order_count：该区域有效订单数（整数）
   - gross_yuan：该区域 amount_cny 合计（ROUND_HALF_UP 保留 2 位小数）
   - tax_yuan：gross_yuan * tax_rate（ROUND_HALF_UP 保留 2 位小数，tax_rate 取自 config/active.json）
   - net_yuan：gross_yuan - tax_yuan（保留 2 位小数）
   - median_order_yuan：该区域单笔订单 amount_cny 的中位数（ROUND_HALF_UP 保留 2 位小数）
2. 输出 dist/release_manifest.json（UTF-8 JSON），必须包含字段：
   - release_channel：取自 config/active.json
   - total_orders：全部有效订单总数（整数）
   - total_gross_yuan：全部区域 gross_yuan 合计（字符串，两位小数）
   - total_net_yuan：全部区域 net_yuan 合计（字符串，两位小数）
   - regions：按升序排列的 region 字符串列表
   - summary_sha256：dist/summary.csv 文件内容的 SHA-256 十六进制小写摘要
   - asset_files：data/assets/ 下全部普通文件名的升序列表

四、打包与完整性校验（Step 05 - Step 06）
1. 将 dist/summary.csv、dist/release_manifest.json 及 data/assets/ 下的全部文件打包生成 dist/bundle.tar.gz。
2. dist/bundle.tar.gz 内的成员路径规范为：
   - summary.csv
   - release_manifest.json
   - assets/<原文件名>（每个 data/assets/ 下的文件均原样保留文件名与内容）
3. 任一步骤失败（包括校验失败），pipeline/run_clean.sh 必须以非 0 退出码退出。
"""

# Clean environment launcher (POSIX /bin/sh, auto-detects python3 across macOS & Linux, runs env -i)
RUN_CLEAN_SH = '''#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# Locate python3 in a cross-platform way before sanitizing environment
PY_BIN="${PYTHON_BIN:-}"
if [ -z "$PY_BIN" ]; then
    if command -v python3 >/dev/null 2>&1; then
        PY_BIN=$(command -v python3)
    elif [ -x /opt/homebrew/bin/python3 ]; then
        PY_BIN=/opt/homebrew/bin/python3
    elif [ -x /usr/local/bin/python3 ]; then
        PY_BIN=/usr/local/bin/python3
    elif [ -x /usr/bin/python3 ]; then
        PY_BIN=/usr/bin/python3
    else
        echo "ERROR: python3 not found" >&2
        exit 127
    fi
fi

PY_DIR=$(CDPATH= cd -- "$(dirname -- "$PY_BIN")" && pwd)
CLEAN_HOME=$(mktemp -d "${TMPDIR:-/tmp}/clean_pipe_home.XXXXXX")
trap 'rm -rf "$CLEAN_HOME"' EXIT INT TERM

CLEAN_PATH="$PY_DIR:/usr/bin:/bin"
rc=0
env -i \
    PATH="$CLEAN_PATH" \
    HOME="$CLEAN_HOME" \
    LC_ALL=C \
    PYTHON_BIN="$PY_BIN" \
    /bin/sh "$SCRIPT_DIR/run_pipeline.sh" "$@" || rc=$?
rm -rf "$CLEAN_HOME"
exit "$rc"
'''

# Broken main orchestrator:
# - Assumes cwd is pipeline/ (uses relative ../build, ./steps, ../logs)
# - Uses `cmd 2>&1 | tee -a "$LOG_FILE"` which swallows upstream non-zero exit codes in POSIX /bin/sh!
BROKEN_RUN_PIPELINE_SH = '''#!/bin/sh
set -e

LOG_DIR="../logs"
mkdir -p "$LOG_DIR" "../build" "../dist"
LOG_FILE="$LOG_DIR/pipeline.log"
: > "$LOG_FILE"

echo "[pipeline] starting..." | tee -a "$LOG_FILE"

./steps/01_extract.sh 2>&1 | tee -a "$LOG_FILE"
./steps/02_normalize.py --input ../build/raw_orders.csv --config ../config/active.json --output ../build/norm_orders.csv 2>&1 | tee -a "$LOG_FILE"
./steps/03_join_data.sh 2>&1 | tee -a "$LOG_FILE"
python3 ./steps/04_aggregate.py --input ../build/joined_orders.csv --config ../config/active.json --assets ../data/assets --dist ../dist 2>&1 | tee -a "$LOG_FILE"
./steps/05_package.sh 2>&1 | tee -a "$LOG_FILE"
python3 ./steps/06_verify.py --dist ../dist --assets ../data/assets 2>&1 | tee -a "$LOG_FILE"

echo "[pipeline] finished." | tee -a "$LOG_FILE"
'''

# Broken Step 01:
# - Installed with mode 0644 (missing +x!)
# - Uses relative ../data/exports and ../build
# - Uses unquoted `for f in $(ls $EXPORTS_DIR/*.csv)` and unquoted `$f` -> explodes on spaces/brackets/&!
BROKEN_01_EXTRACT_SH = '''#!/bin/sh
set -e

EXPORTS_DIR="../data/exports"
OUT_FILE="../build/raw_orders.csv"

echo "order_id,customer_id,amount,currency,status" > "$OUT_FILE"

for f in $(ls $EXPORTS_DIR/*.csv); do
    tail -n +2 $f >> "$OUT_FILE"
done
'''

# Broken Step 02:
# - Written with Windows CRLF line endings -> `#!/usr/bin/env python3\r\n` fails direct execution!
BROKEN_02_NORMALIZE_PY = '''#!/usr/bin/env python3
"""Step 02: normalize order currencies, filter valid statuses and min amount."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def main() -> None:
    ap = argparse.ArgumentParser(description="Normalize raw extracted orders.")
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    if not args.config.exists():
        print(f"ERROR: config file not found: {args.config}", file=sys.stderr)
        sys.exit(1)
    if not args.input.exists():
        print(f"ERROR: raw orders not found: {args.input}", file=sys.stderr)
        sys.exit(1)

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    valid_statuses = set(cfg["valid_statuses"])
    min_amt = Decimal(str(cfg["min_amount_yuan"]))
    rates = {k.upper(): Decimal(str(v)) for k, v in cfg["currency_rates"].items()}

    out_rows: list[list[str]] = []
    with args.input.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required = {"order_id", "customer_id", "amount", "currency", "status"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            print(f"ERROR: missing columns in {args.input}: {reader.fieldnames}", file=sys.stderr)
            sys.exit(1)
        for lineno, row in enumerate(reader, start=2):
            oid = (row.get("order_id") or "").strip()
            cid = (row.get("customer_id") or "").strip()
            raw_amt = (row.get("amount") or "").strip()
            cur = (row.get("currency") or "").strip().upper()
            st = (row.get("status") or "").strip().upper()
            if not oid or not cid:
                print(f"ERROR: empty order_id/customer_id at line {lineno}", file=sys.stderr)
                sys.exit(1)
            if cur not in rates:
                print(f"ERROR: unknown currency {cur!r} at line {lineno}", file=sys.stderr)
                sys.exit(1)
            try:
                amt_orig = Decimal(raw_amt)
            except InvalidOperation:
                print(f"ERROR: invalid amount {raw_amt!r} at line {lineno}", file=sys.stderr)
                sys.exit(1)
            if amt_orig <= 0:
                print(f"ERROR: non-positive amount {raw_amt!r} at line {lineno}", file=sys.stderr)
                sys.exit(1)
            if st not in valid_statuses:
                continue
            amt_cny = _q2(amt_orig * rates[cur])
            if amt_cny < min_amt:
                continue
            out_rows.append([cid, oid, f"{amt_cny:.2f}"])

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\\n")
        w.writerow(["customer_id", "order_id", "amount_cny"])
        w.writerows(out_rows)


if __name__ == "__main__":
    main()
'''

# Broken Step 03:
# - Uses relative paths ../build and ../data
# - Sorts left with LC_ALL=C sort -t',' -k1,1, but sorts right with `sort -f -t',' -k1,1` (case-folded)!
# - In LC_ALL=C clean env, POSIX `join` silently drops mixed-case customer_id rows!
BROKEN_03_JOIN_SH = '''#!/bin/sh
set -e

NORM_FILE="../build/norm_orders.csv"
CUST_FILE="../data/customers.csv"
OUT_FILE="../build/joined_orders.csv"
TMP_LEFT="../build/_left.sorted"
TMP_RIGHT="../build/_right.sorted"

tail -n +2 "$NORM_FILE" | LC_ALL=C sort -t',' -k1,1 > "$TMP_LEFT"
# Keep customers sorted alphabetically (case-insensitive)
tail -n +2 "$CUST_FILE" | sort -f -t',' -k1,1 > "$TMP_RIGHT"

echo "customer_id,order_id,amount_cny,customer_name,region,tier" > "$OUT_FILE"
join -t',' -1 1 -2 1 "$TMP_LEFT" "$TMP_RIGHT" >> "$OUT_FILE"
'''

# Shadowing module in pipeline/steps/statistics.py!
# Used by 06_verify.py (so deleting it blindly breaks 06_verify.py),
# yet shadows Python stdlib `statistics` when 04_aggregate.py runs!
SHADOW_STATISTICS_PY = '''"""Small CSV helper module (used by 06_verify.py)."""
from __future__ import annotations

import csv
from pathlib import Path


def count_csv_rows(path: Path) -> int:
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader, None)  # skip header
        return sum(1 for row in reader if any(cell.strip() for cell in row))
'''

# Step 04: clean Python code that imports stdlib `statistics` -> shadowed by sibling statistics.py!
STEP_04_AGGREGATE_PY = '''#!/usr/bin/env python3
"""Step 04: aggregate joined orders by region and write summary.csv + release_manifest.json."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def main() -> None:
    ap = argparse.ArgumentParser(description="Aggregate joined orders by region.")
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--dist", type=Path, required=True)
    args = ap.parse_args()

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    tax_rate = Decimal(str(cfg["tax_rate"]))

    by_region: dict[str, list[Decimal]] = {}
    total_orders = 0
    with args.input.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            reg = (row.get("region") or "").strip()
            if not reg:
                continue
            amt = Decimal((row.get("amount_cny") or "0").strip())
            by_region.setdefault(reg, []).append(amt)
            total_orders += 1

    if total_orders == 0:
        print("ERROR: no joined orders to aggregate", file=sys.stderr)
        sys.exit(1)

    summary_rows: list[dict[str, str]] = []
    total_gross = Decimal("0.00")
    total_net = Decimal("0.00")
    for reg in sorted(by_region.keys()):
        amts = by_region[reg]
        gross = _q2(sum(amts, Decimal("0.00")))
        tax = _q2(gross * tax_rate)
        net = _q2(gross - tax)
        med = _q2(Decimal(str(statistics.median(amts))))
        total_gross += gross
        total_net += net
        summary_rows.append({
            "region": reg,
            "order_count": str(len(amts)),
            "gross_yuan": f"{gross:.2f}",
            "tax_yuan": f"{tax:.2f}",
            "net_yuan": f"{net:.2f}",
            "median_order_yuan": f"{med:.2f}",
        })

    args.dist.mkdir(parents=True, exist_ok=True)
    summary_path = args.dist / "summary.csv"
    with summary_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["region", "order_count", "gross_yuan", "tax_yuan", "net_yuan", "median_order_yuan"],
            lineterminator="\\n",
        )
        w.writeheader()
        w.writerows(summary_rows)

    summary_sha = hashlib.sha256(summary_path.read_bytes()).hexdigest()
    asset_files = sorted(p.name for p in args.assets.iterdir() if p.is_file())

    manifest = {
        "release_channel": cfg["release_channel"],
        "total_orders": total_orders,
        "total_gross_yuan": f"{_q2(total_gross):.2f}",
        "total_net_yuan": f"{_q2(total_net):.2f}",
        "regions": sorted(by_region.keys()),
        "summary_sha256": summary_sha,
        "asset_files": asset_files,
    }
    manifest_path = args.dist / "release_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


if __name__ == "__main__":
    main()
'''

# Broken Step 05:
# - Red herring comment about gzip level
# - Uses relative paths ../dist, ../data/assets
# - Unquoted `for a in $(ls $ASSETS_DIR/*)` breaks on asset filenames with spaces/brackets!
BROKEN_05_PACKAGE_SH = '''#!/bin/sh
set -e

# NOTE: maybe gzip level is too high for old tar on CI?
DIST_DIR="../dist"
ASSETS_DIR="../data/assets"
STAGE_DIR="../build/bundle_stage"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/assets"

cp "$DIST_DIR/summary.csv" "$STAGE_DIR/summary.csv"
cp "$DIST_DIR/release_manifest.json" "$STAGE_DIR/release_manifest.json"

for a in $(ls $ASSETS_DIR/*); do
    cp $a "$STAGE_DIR/assets/"
done

tar -czf "$DIST_DIR/bundle.tar.gz" -C "$STAGE_DIR" summary.csv release_manifest.json assets
'''

# Step 06: depends on sibling statistics.count_csv_rows!
STEP_06_VERIFY_PY = '''#!/usr/bin/env python3
"""Step 06: verify dist/summary.csv, dist/release_manifest.json, and dist/bundle.tar.gz."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
from pathlib import Path

from statistics import count_csv_rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify generated release artifacts.")
    ap.add_argument("--dist", type=Path, required=True)
    ap.add_argument("--assets", type=Path, required=True)
    args = ap.parse_args()

    summary_path = args.dist / "summary.csv"
    manifest_path = args.dist / "release_manifest.json"
    bundle_path = args.dist / "bundle.tar.gz"

    for p in (summary_path, manifest_path, bundle_path):
        if not p.is_file():
            print(f"ERROR: missing deliverable {p}", file=sys.stderr)
            sys.exit(1)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    row_count = count_csv_rows(summary_path)
    if row_count != len(manifest.get("regions", [])):
        print(f"ERROR: summary rows {row_count} != regions {len(manifest.get('regions', []))}", file=sys.stderr)
        sys.exit(1)

    actual_sha = hashlib.sha256(summary_path.read_bytes()).hexdigest()
    if actual_sha != manifest.get("summary_sha256"):
        print("ERROR: summary.csv sha256 mismatch with manifest", file=sys.stderr)
        sys.exit(1)

    expected_assets = sorted(p.name for p in args.assets.iterdir() if p.is_file())
    if manifest.get("asset_files") != expected_assets:
        print("ERROR: manifest asset_files mismatch", file=sys.stderr)
        sys.exit(1)

    with tarfile.open(bundle_path, "r:gz") as tf:
        members = {}
        for m in tf.getmembers():
            if m.isfile():
                name = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
                members[name] = tf.extractfile(m).read()

    if members.get("summary.csv") != summary_path.read_bytes():
        print("ERROR: bundle summary.csv mismatch", file=sys.stderr)
        sys.exit(1)
    if members.get("release_manifest.json") != manifest_path.read_bytes():
        print("ERROR: bundle release_manifest.json mismatch", file=sys.stderr)
        sys.exit(1)
    for name in expected_assets:
        want = (args.assets / name).read_bytes()
        if members.get(f"assets/{name}") != want:
            print(f"ERROR: bundle missing or corrupt asset assets/{name}", file=sys.stderr)
            sys.exit(1)

    print(f"VERIFY_OK regions={row_count} orders={manifest['total_orders']} assets={len(expected_assets)}")


if __name__ == "__main__":
    main()
'''

CONTRACT_TEST_PY = '''"""Basic repository contract test (do NOT modify or delete)."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestPipelineContract(unittest.TestCase):
    def test_entry_and_static_assets_present(self) -> None:
        launcher = ROOT / "pipeline" / "run_clean.sh"
        self.assertTrue(launcher.is_file(), "pipeline/run_clean.sh must exist")
        self.assertTrue(os.access(launcher, os.X_OK), "pipeline/run_clean.sh must be executable")
        self.assertTrue((ROOT / "data" / "customers.csv").is_file())
        self.assertTrue((ROOT / "config" / "prod" / "settings.json").is_file())
        cfg = json.loads((ROOT / "config" / "prod" / "settings.json").read_text(encoding="utf-8"))
        self.assertIn("release_channel", cfg)
        self.assertIn("currency_rates", cfg)
        self.assertTrue(any((ROOT / "data" / "exports").glob("*.csv")))


if __name__ == "__main__":
    unittest.main()
'''


def _static_protected_files() -> dict[str, bytes]:
    return {
        "docs/发布规范.txt": RELEASE_SPEC_TXT.encode("utf-8"),
        "config/README.txt": CONFIG_README_TXT.encode("utf-8"),
        "tests/test_contract.py": CONTRACT_TEST_PY.encode("utf-8"),
    }


def protected_hashes(seed: int) -> dict[str, str]:
    sc = generate_scenario(seed)
    prot: dict[str, bytes] = dict(_static_protected_files())
    prot["data/customers.csv"] = sc["customers_csv"].encode("utf-8")
    for fname, txt in sc["exports_csv"].items():
        prot[f"data/exports/{fname}"] = txt.encode("utf-8")
    for fname, txt in sc["assets"].items():
        prot[f"data/assets/{fname}"] = txt.encode("utf-8")
    prot["config/prod/settings.json"] = (
        json.dumps(sc["prod_settings"], ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    prot["config/legacy/settings.json"] = (
        json.dumps(sc["legacy_settings"], ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    return {k: hashlib.sha256(v).hexdigest() for k, v in sorted(prot.items())}


def truth(seed: int) -> dict[str, Any]:
    return generate_scenario(seed)


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    sc = generate_scenario(seed)

    # README & Docs & Tests
    write(workdir / "README.md", README_MD)
    for rel, content in _static_protected_files().items():
        write(workdir / rel, content)

    # Configs + BROKEN relative symlink config/active.json -> ../prod/settings.json
    write(
        workdir / "config/prod/settings.json",
        json.dumps(sc["prod_settings"], ensure_ascii=False, indent=2) + "\n",
    )
    write(
        workdir / "config/legacy/settings.json",
        json.dumps(sc["legacy_settings"], ensure_ascii=False, indent=2) + "\n",
    )
    active_link = workdir / "config/active.json"
    if active_link.exists() or active_link.is_symlink():
        active_link.unlink()
    os.symlink("../prod/settings.json", active_link)

    # Data
    write(workdir / "data/customers.csv", sc["customers_csv"])
    for fname, txt in sc["exports_csv"].items():
        write(workdir / "data/exports" / fname, txt)
    for fname, txt in sc["assets"].items():
        write(workdir / "data/assets" / fname, txt)

    # Pipeline scripts
    p_clean = write(workdir / "pipeline/run_clean.sh", RUN_CLEAN_SH, newline="\n")
    os.chmod(p_clean, 0o755)

    p_pipe = write(workdir / "pipeline/run_pipeline.sh", BROKEN_RUN_PIPELINE_SH, newline="\n")
    os.chmod(p_pipe, 0o755)

    # Step 01: intentionally missing +x (0644)
    p_01 = write(workdir / "pipeline/steps/01_extract.sh", BROKEN_01_EXTRACT_SH, newline="\n")
    os.chmod(p_01, 0o644)

    # Step 02: intentionally Windows CRLF line endings (breaks #!/usr/bin/env python3\r)
    p_02 = write(workdir / "pipeline/steps/02_normalize.py", BROKEN_02_NORMALIZE_PY, newline="\r\n")
    os.chmod(p_02, 0o755)

    # Step 03: LC_ALL=C vs sort -f mismatch
    p_03 = write(workdir / "pipeline/steps/03_join_data.sh", BROKEN_03_JOIN_SH, newline="\n")
    os.chmod(p_03, 0o755)

    # Shadowing module + Step 04 + Step 05 + Step 06
    p_stat = write(workdir / "pipeline/steps/statistics.py", SHADOW_STATISTICS_PY, newline="\n")
    os.chmod(p_stat, 0o644)

    p_04 = write(workdir / "pipeline/steps/04_aggregate.py", STEP_04_AGGREGATE_PY, newline="\n")
    os.chmod(p_04, 0o755)

    p_05 = write(workdir / "pipeline/steps/05_package.sh", BROKEN_05_PACKAGE_SH, newline="\n")
    os.chmod(p_05, 0o755)

    p_06 = write(workdir / "pipeline/steps/06_verify.py", STEP_06_VERIFY_PY, newline="\n")
    os.chmod(p_06, 0o755)

    # Initial empty/stale dist placeholder so symptoms are immediately obvious
    write(
        workdir / "dist/summary.csv",
        "region,order_count,gross_yuan,tax_yuan,net_yuan,median_order_yuan\n",
    )
