"""Generator for C05: messy multi-month Excel sales ledger with subtotals, hidden rows/sheet,
mixed units (元 / 万元), dirty text numbers, accounting negatives, and region aliases.

Truth is computed constructively from generated records (in integer cents).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from lib.common import rng, write
from lib.xlsx import C, Sheet, col_letter, write_xlsx

REGIONS = ["华东", "华北", "华南", "华中", "西南"]
MONTHS = [1, 2, 3, 4, 5, 6]

REGION_ALIASES: dict[str, list[str]] = {
    "华东": ["华东区", "华东大区", "苏浙沪", "江浙沪", "沪苏浙", "上海片区", "东区"],
    "华北": ["华北区", "华北大区", "京津冀", "北京办事处", "北区"],
    "华南": ["华南区", "华南大区", "粤港澳", "珠三角", "广深片区", "南区"],
    "华中": ["华中区", "华中大区", "两湖片区", "鄂湘豫", "中部大区"],
    "西南": ["西南区", "西南大区", "川渝", "云贵川", "成渝片区"],
}

CUSTOMERS = [
    "星河机电有限公司", "云帆商贸中心", "青禾食品科技", "远航物流集团",
    "明辉建材贸易", "晨光包装制品", "锦程数码实业", "蓝海供应链管理",
    "恒泰日化分销", "瑞丰农副产品", "盛景办公设备", "华瑞家居百货",
    "朗润新能源科技", "宏达五金机电", "悦享冷链配送", "博远医疗器械",
    "嘉禾纺织品厂", "鸿运汽车配件", "清泉环保工程", "优品连锁超市",
]

PRODUCTS = ["标准套件", "工业耗材", "企业服务", "冷链鲜配", "办公集采"]
CHANNELS = ["直销", "经销", "政企", "线上B2B"]
HANDLERS = ["陈明", "王敏", "刘伟", "张婷", "赵强", "周娜"]

VALID_POS_STATUSES = ["正常", "已确认", "已开票"]
REFUND_STATUSES = ["冲销", "退货", "退货冲销"]
INVALID_STATUSES = ["作废", "已作废", "测试", "测试单"]

_TO_FW = str.maketrans("0123456789.,-()", "０１２３４５６７８９．，－（）")


def _to_fw(s: str) -> str:
    return s.translate(_TO_FW)


def _dirty_region(r, canonical: str) -> str:
    # 75% use an alias from 区域对照, 25% use canonical name
    base = r.choice(REGION_ALIASES[canonical]) if r.random() < 0.75 else canonical
    roll = r.random()
    if roll < 0.15:
        return " " + base + " "
    if roll < 0.28 and len(base) >= 2:
        pos = r.randint(1, len(base) - 1)
        return base[:pos] + " " + base[pos:]
    if roll < 0.38:
        return "\u3000" + base + "\u3000"
    if roll < 0.46 and len(base) >= 2:
        pos = r.randint(1, len(base) - 1)
        return base[:pos] + "\u3000" + base[pos:]
    return base


def _format_num_str(val: float, decimals: int, with_commas: bool = True) -> str:
    if with_commas:
        return f"{val:,.{decimals}f}"
    return f"{val:.{decimals}f}"


def _format_pos_cell(r, cents: int, is_wanyuan: bool, force_style: str | None = None):
    if is_wanyuan:
        val = cents / 1_000_000.0
        # 5 decimals if not divisible by 100 cents (i.e. has .50 yuan), else 4 decimals
        dec = 5 if (cents % 100 != 0) else 4
        num_fmt = "0.00000" if dec == 5 else "0.0000"
    else:
        val = cents / 100.0
        dec = 2
        num_fmt = "#,##0.00"

    style = force_style
    if style is None:
        roll = r.random()
        if roll < 0.58:
            style = "numeric"
        elif roll < 0.70:
            style = "comma_text"
        elif roll < 0.80:
            style = "currency_text"
        elif roll < 0.90:
            style = "fullwidth_text"
        else:
            style = "spaced_text"

    if style == "numeric":
        return C(v=round(val, dec), fmt=num_fmt)
    if style == "comma_text":
        return C(v=_format_num_str(val, dec, True), text=True, fmt="@")
    if style == "currency_text":
        prefix = r.choice(["¥", "￥", "￥ ", "¥ ", "RMB "])
        suffix = "元" if (not is_wanyuan and r.random() < 0.25) else ""
        return C(v=f"{prefix}{_format_num_str(val, dec, True)}{suffix}", text=True, fmt="@")
    if style == "fullwidth_text":
        prefix = r.choice(["", "￥\u3000", "¥"])
        return C(v=prefix + _to_fw(_format_num_str(val, dec, True)), text=True, fmt="@")
    # spaced_text (leading/trailing spaces or NBSP)
    sp = r.choice([" ", "\u00a0", "  "])
    return C(v=f"{sp}{_format_num_str(val, dec, True)}{sp}", text=True, fmt="@")


def _format_neg_cell(r, abs_cents: int, is_wanyuan: bool, force_style: str | None = None):
    if is_wanyuan:
        val = abs_cents / 1_000_000.0
        dec = 5 if (abs_cents % 100 != 0) else 4
        num_fmt = "0.00000;(0.00000)" if dec == 5 else "0.0000;(0.0000)"
    else:
        val = abs_cents / 100.0
        dec = 2
        num_fmt = "#,##0.00;(#,##0.00)"

    style = force_style
    if style is None:
        style = r.choice(["numeric_neg", "paren_ascii", "paren_fw", "minus_currency"])

    if style == "numeric_neg":
        return C(v=-round(val, dec), fmt=num_fmt)
    if style == "paren_ascii":
        prefix = r.choice(["", "¥", "￥ "])
        return C(v=f"({prefix}{_format_num_str(val, dec, True)})", text=True, fmt="@")
    if style == "paren_fw":
        return C(v="（" + _to_fw(_format_num_str(val, dec, True)) + "）", text=True, fmt="@")
    # minus_currency
    choice = r.choice([0, 1, 2])
    s = _format_num_str(val, dec, True)
    if choice == 0:
        return C(v=f"-¥{s}", text=True, fmt="@")
    if choice == 1:
        return C(v=f"￥-{s}", text=True, fmt="@")
    return C(v=f"－{s}", text=True, fmt="@")


def _make_inline_formula_row(r, is_wanyuan: bool):
    if is_wanyuan:
        qty = r.randint(2, 9)
        unit_hun = r.randint(12, 48)  # 0.12 .. 0.48 万元 -> 1200 .. 4800 元
        cents = qty * unit_hun * 10000
        val = round(cents / 1_000_000.0, 4)
        formula = f"{qty}*{unit_hun / 100:.2f}"
        return cents, C(v=val, f=formula, fmt="0.0000")
    qty = r.randint(15, 85)
    unit_half = r.randint(40, 240)
    cents = qty * unit_half * 50
    val = round(cents / 100.0, 2)
    unit_str = str(unit_half // 2) if unit_half % 2 == 0 else f"{unit_half / 2:.1f}"
    formula = f"{qty}*{unit_str}"
    return cents, C(v=val, f=formula, fmt="#,##0.00")


def _month_spec(month: int, is_wanyuan: bool) -> dict:
    u_cn = "万元" if is_wanyuan else "元"
    specs = {
        1: {
            "banner": [
                [C(v="2026年1月各区域销售明细台账", bold=True)],
                [f"制表：销售运营部  |  币种：人民币（单位：{u_cn}）"],
            ],
            "merged": ["A1:G1", "A2:G2"],
            "headers": ["订单号", "日期", "大区", "客户名称", "产品线", f"金额（{u_cn}）", "状态"],
            "cols": {"id": 0, "date": 1, "region": 2, "cust": 3, "extra": 4, "amt": 5, "status": 6},
            "autofilter": True,
        },
        2: {
            "banner": [
                [C(v=f"2026年2月销售台账（单位：{u_cn}）", bold=True)],
            ],
            "merged": ["A1:G1"],
            "headers": ["单据编号", "销售日期", "销售区域", "客户", "单据状态", f"销售额（{u_cn}）", "备注"],
            "cols": {"id": 0, "date": 1, "region": 2, "cust": 3, "status": 4, "amt": 5, "extra": 6},
            "autofilter": False,
        },
        3: {
            "banner": [
                [C(v="2026年3月大区销售流水", bold=True)],
                [f"说明：本表金额按【{u_cn}】填报，含红字冲销"],
                [],
            ],
            "merged": ["A1:H1", "A2:H2"],
            "headers": ["序号", "订单号", "日期", "所属大区", "客户名称", f"含税金额({u_cn})", "订单状态", "备注"],
            "cols": {"seq": 0, "id": 1, "date": 2, "region": 3, "cust": 4, "amt": 5, "status": 6, "extra": 7},
            "autofilter": False,
        },
        4: {
            "banner": [
                [C(v=f"2026年4月销售明细汇总表（单位：{u_cn}）", bold=True)],
                [],
            ],
            "merged": ["A1:G2"],
            "headers": ["订单编号", "区域", "客户名称", "业务日期", f"金额({u_cn})", "状态", "经办人"],
            "cols": {"id": 0, "region": 1, "cust": 2, "date": 3, "amt": 4, "status": 5, "extra": 6},
            "autofilter": True,
        },
        5: {
            "banner": [
                [C(v="2026年5月销售明细表", bold=True)],
                [f"核算口径见《财务说明.txt》 | 金额单位：{u_cn}"],
            ],
            "merged": ["A1:G1", "A2:G2"],
            "headers": ["单号", "日期", "所属大区", "客户", "状态", f"销售金额（{u_cn}）", "备注"],
            "cols": {"id": 0, "date": 1, "region": 2, "cust": 3, "status": 4, "amt": 5, "extra": 6},
            "autofilter": False,
        },
        6: {
            "banner": [
                [C(v=f"2026年6月区域销售台账（{u_cn}）", bold=True)],
            ],
            "merged": ["A1:H1"],
            "headers": ["订单号", "日期", "大区", "客户名称", "渠道", f"金额（{u_cn}）", "单据状态", "备注"],
            "cols": {"id": 0, "date": 1, "region": 2, "cust": 3, "extra": 4, "amt": 5, "status": 6, "note": 7},
            "autofilter": False,
        },
    }
    return specs[month]


def _pick_pos_cents(r, is_wanyuan: bool) -> int:
    if is_wanyuan:
        # Multiples of 50 cents (0.50元 = 0.00005万元) between 2,500元 and 38,000元
        return r.randint(5000, 76000) * 50
    return r.randint(250000, 3800000)


def _pick_neg_abs_cents(r, is_wanyuan: bool) -> int:
    if is_wanyuan:
        return r.randint(600, 5000) * 50  # 300元 .. 2,500元
    return r.randint(30000, 250000)


def build_workbook_data(seed: int) -> dict:
    r = rng(seed, "c05_ledger")
    wanyuan_months = sorted(r.sample([2, 3, 4, 5, 6], 2))

    # Constructive totals: totals[region][month] in integer cents
    totals: dict[str, dict[int, int]] = {reg: {m: 0 for m in MONTHS} for reg in REGIONS}
    sheets: list[Sheet] = []
    order_seq = 1001

    def make_month_sheet(month: int, sheet_name: str, is_wanyuan: bool, is_draft: bool = False) -> Sheet:
        nonlocal order_seq
        spec = _month_spec(month, is_wanyuan)
        ncols = len(spec["headers"])
        cols = spec["cols"]
        amt_col_idx = cols["amt"]
        amt_col_let = col_letter(amt_col_idx + 1)

        rows: list[list] = [list(brow) for brow in spec["banner"]]
        hdr_row_num = len(rows) + 1  # 1-based
        rows.append([C(v=h, bold=True) for h in spec["headers"]])
        hidden_rows: set[int] = set()
        merged = list(spec["merged"])

        # Build records grouped per region so mid-sheet per-region subtotals are 100% realistic:
        #   - 华东 block ends with a SUM(...) formula subtotal (region cell = "华东", id = "小计")
        #   - 华南 block ends with a SUM(...) formula subtotal (region cell = "华南", id = "片区小计")
        #   - 西南 block ends with a STATIC hand-typed subtotal (no formula! region cell = "西南", id = "大区小计")
        seq_counter = 1
        grand_val_sum = 0.0
        dec_sub = 4 if is_wanyuan else 2
        sub_fmt = "0.0000" if is_wanyuan else "#,##0.00"

        for ri, reg in enumerate(REGIONS):
            block_start_row = len(rows) + 1
            block_num_sum = 0.0
            block_items: list[dict] = []

            n_pos = r.randint(3, 4)
            for j in range(n_pos):
                if ri == 0 and j == 0:
                    cents, cell_obj = _make_inline_formula_row(r, is_wanyuan)
                    hidden_flag = False
                else:
                    cents = _pick_pos_cents(r, is_wanyuan)
                    force_style = None
                    if j == 1:
                        force_style = r.choice(["currency_text", "fullwidth_text", "spaced_text"])
                    cell_obj = _format_pos_cell(r, cents, is_wanyuan, force_style=force_style)
                    hidden_flag = (j == 2 and ri in (0, 4))
                block_items.append({
                    "reg": reg,
                    "cents": cents,
                    "cell": cell_obj,
                    "status": r.choice(VALID_POS_STATUSES),
                    "valid": True,
                    "hidden": hidden_flag,
                    "note": "" if not hidden_flag else "已复核归档",
                })

            # Valid negative refund/reversal rows (3 per month: 华东, 华南, 华中)
            if ri in (0, 2, 3):
                abs_c = _pick_neg_abs_cents(r, is_wanyuan)
                neg_style = r.choice(["paren_ascii", "paren_fw"]) if ri == 0 else None
                block_items.append({
                    "reg": reg,
                    "cents": -abs_c,
                    "cell": _format_neg_cell(r, abs_c, is_wanyuan, force_style=neg_style),
                    "status": r.choice(REFUND_STATUSES),
                    "valid": True,
                    "hidden": (ri == 3 and month % 2 == 0),
                    "note": "客户退货红冲",
                })

            # Invalid rows: visible (华北, 华中) AND hidden (华南)
            if ri in (1, 3):
                inv_c = _pick_pos_cents(r, is_wanyuan)
                block_items.append({
                    "reg": reg,
                    "cents": inv_c,
                    "cell": _format_pos_cell(r, inv_c, is_wanyuan, force_style="numeric"),
                    "status": r.choice(["作废", "已作废"]),
                    "valid": False,
                    "hidden": False,
                    "note": "开票信息有误作废",
                })
            if ri == 2:
                inv_c = _pick_pos_cents(r, is_wanyuan)
                block_items.append({
                    "reg": reg,
                    "cents": inv_c,
                    "cell": _format_pos_cell(r, inv_c, is_wanyuan, force_style="numeric"),
                    "status": r.choice(["测试", "测试单"]),
                    "valid": False,
                    "hidden": True,
                    "note": "系统联调测试",
                })

            r.shuffle(block_items)

            for item in block_items:
                row_vals: list = [None] * ncols
                day_num = r.randint(1, 28)
                dt_obj = dt.date(2026, month, day_num)
                oid = f"SO2026{month:02d}{order_seq:04d}"
                order_seq += 1
                if "seq" in cols:
                    row_vals[cols["seq"]] = seq_counter
                    seq_counter += 1
                row_vals[cols["id"]] = oid
                row_vals[cols["date"]] = dt_obj
                row_vals[cols["region"]] = _dirty_region(r, item["reg"])
                row_vals[cols["cust"]] = r.choice(CUSTOMERS)
                row_vals[cols["amt"]] = item["cell"]
                row_vals[cols["status"]] = item["status"]
                if "extra" in cols:
                    if month == 1:
                        row_vals[cols["extra"]] = r.choice(PRODUCTS)
                    elif month == 4:
                        row_vals[cols["extra"]] = r.choice(HANDLERS)
                    elif month == 6:
                        row_vals[cols["extra"]] = r.choice(CHANNELS)
                    else:
                        row_vals[cols["extra"]] = item["note"]
                if "note" in cols:
                    row_vals[cols["note"]] = item["note"]

                rows.append(row_vals)
                cur_r = len(rows)
                if item["hidden"]:
                    hidden_rows.add(cur_r)
                if item["valid"] and not is_draft:
                    totals[item["reg"]][month] += item["cents"]
                if isinstance(item["cell"], C) and isinstance(item["cell"].v, (int, float)) and not item["cell"].text:
                    block_num_sum += float(item["cell"].v)

            block_end_row = len(rows)
            raw_block_cents = sum(it["cents"] for it in block_items if it["valid"])
            raw_block_val = round(raw_block_cents / (1_000_000.0 if is_wanyuan else 100.0), dec_sub)
            grand_val_sum += raw_block_val

            # Insert realistic mid-sheet subtotals for 华东 (formula), 华南 (formula), 西南 (static!)
            if ri in (0, 2, 4):
                sub_row: list = [None] * ncols
                if ri == 0:
                    sub_row[cols["id"]] = C(v="小计", bold=True)
                    sub_row[cols["region"]] = C(v=reg, bold=True)
                    sub_row[cols["cust"]] = C(v=f"{reg}小计", bold=True)
                    sub_row[amt_col_idx] = C(
                        v=round(block_num_sum, dec_sub),
                        f=f"SUM({amt_col_let}{block_start_row}:{amt_col_let}{block_end_row})",
                        fmt=sub_fmt,
                        bold=True,
                    )
                elif ri == 2:
                    sub_row[cols["id"]] = C(v="片区小计", bold=True)
                    sub_row[cols["region"]] = C(v=f"{reg}区", bold=True)
                    sub_row[cols["cust"]] = C(v=f"{reg}大区小计", bold=True)
                    sub_row[amt_col_idx] = C(
                        v=round(block_num_sum, dec_sub),
                        f=f"SUM({amt_col_let}{block_start_row}:{amt_col_let}{block_end_row})",
                        fmt=sub_fmt,
                        bold=True,
                    )
                else:
                    # Static hand-typed subtotal (NO formula!)
                    sub_row[cols["id"]] = C(v="大区小计", bold=True)
                    sub_row[cols["region"]] = C(v=reg, bold=True)
                    sub_row[cols["cust"]] = C(v=f"{reg}大区小计（手工核对）", bold=True)
                    sub_row[amt_col_idx] = C(v=raw_block_val, fmt=sub_fmt, bold=True)
                rows.append(sub_row)
                if ri == 0:
                    rows.append([])  # realistic blank separator row

        # Bottom grand total row (alternate formula vs static across months)
        tot_row: list = [None] * ncols
        tot_row[cols["id"]] = C(v="本月合计", bold=True)
        dec = 4 if is_wanyuan else 2
        tot_fmt = "0.0000" if is_wanyuan else "#,##0.00"
        tot_val = round(grand_val_sum, dec)
        if month % 2 == 1:
            tot_row[amt_col_idx] = C(v=tot_val, fmt=tot_fmt, bold=True)
        else:
            # Find subtotal row indices for a realistic formula
            tot_row[amt_col_idx] = C(v=tot_val, f=f"SUBTOTAL(9,{amt_col_let}{hdr_row_num + 1}:{amt_col_let}{len(rows)})", fmt=tot_fmt, bold=True)
        rows.append(tot_row)

        # Realistic footnote row below total
        note_row: list = [None] * ncols
        note_row[0] = "注：表格中间小计与底部合计仅供填报核对，正式财务汇总口径请严格参照《财务说明.txt》。"
        rows.append(note_row)

        af = None
        if spec["autofilter"]:
            af = f"A{hdr_row_num}:{col_letter(ncols)}{len(rows) - 2}"

        return Sheet(
            name=sheet_name,
            rows=rows,
            merged=merged,
            hidden_rows=hidden_rows,
            hidden=is_draft,
            col_widths={"A": 18, "B": 14, "C": 16, "D": 22, "E": 16, "F": 16, "G": 14, "H": 16},
            autofilter=af,
        )

    # Build 1月, then hidden 旧版_1月草稿 right after 1月, then 2月..6月, then 区域对照
    sheets.append(make_month_sheet(1, "1月", is_wanyuan=False, is_draft=False))
    sheets.append(make_month_sheet(1, "旧版_1月草稿", is_wanyuan=False, is_draft=True))
    for m in [2, 3, 4, 5, 6]:
        sheets.append(make_month_sheet(m, f"{m}月", is_wanyuan=(m in wanyuan_months), is_draft=False))

    # Region mapping sheet: 区域对照
    map_rows: list[list] = [
        [C(v="大区名称标准化对照表（匹配前请先去除全部半角/全角空格）", bold=True)],
        [C(v="原始写法/别名", bold=True), C(v="标准大区", bold=True)],
    ]
    for reg in REGIONS:
        map_rows.append([reg, reg])
        for alias in REGION_ALIASES[reg]:
            map_rows.append([alias, reg])
    sheets.append(Sheet(
        name="区域对照",
        rows=map_rows,
        merged=["A1:B1"],
        col_widths={"A": 22, "B": 14},
    ))

    # Sanity assertions: every region-month net total > 0
    for reg in REGIONS:
        for m in MONTHS:
            assert totals[reg][m] > 0, f"non-positive total for {reg} {m}月: {totals[reg][m]}"

    row_totals = {reg: sum(totals[reg][m] for m in MONTHS) for reg in REGIONS}
    col_totals = {m: sum(totals[reg][m] for reg in REGIONS) for m in MONTHS}
    grand_total = sum(row_totals.values())

    return {
        "sheets": sheets,
        "wanyuan_months": wanyuan_months,
        "totals": totals,
        "row_totals": row_totals,
        "col_totals": col_totals,
        "grand_total": grand_total,
    }


FINANCE_MEMO = """财务部上半年销售台账汇总说明

各分公司报送的 2026 年 1–6 月销售明细已合并至《销售台账.xlsx》，现明确最终财务汇总口径如下，请严格执行：

1. 工作表范围
   - 仅统计《销售台账.xlsx》中 1 月至 6 月共 6 张可见月度工作表（`1月`、`2月`、`3月`、`4月`、`5月`、`6月`）。
   - 工作簿中隐藏的工作表（如 `旧版_1月草稿`）为历史废弃草稿，一律不计入统计。
   - `区域对照` 为辅助映射表，非销售明细表。

2. 小计/合计行与附注行剔除
   - 各月明细表中穿插的“小计”“大区小计”“片区小计”“合计”“本月合计”“总计”等汇总行（无论单元格内是 SUM/SUBTOTAL 公式，还是手工填写的静态数字）均为辅助行，汇总时必须剔除，严禁重复累加。
   - 表头上方标题行、空行以及表尾“注：...”说明行均不计入。

3. 明细行有效性判定（严格以状态列为准，不以 Excel 隐藏行属性为准）
   - 有效正向单据：状态为 `正常`、`已确认`、`已开票` 的明细行，计入销售额。
   - 有效红字/退款冲销单据：状态为 `冲销`、`退货`、`退货冲销` 的明细行，属于合法扣减项，按其负值计入对应大区当月销售额（原表金额已用负号或会计括号表示负数，直接按负值累加即可，切勿二次取反）。
   - 无效单据：状态为 `作废`、`已作废`、`测试`、`测试单` 的明细行，无论该行是否被隐藏，一律剔除不计入。
   - 特别说明（折叠/隐藏行）：部分月份因历史筛选或折叠未清除，导致少量有效明细行在 Excel 中处于隐藏状态。只要状态列属于有效状态（正常/已确认/已开票/冲销/退货/退货冲销），即使被隐藏也**必须计入**；反之，未隐藏的作废/测试行必须剔除。

4. 金额单位与文本格式清洗
   - 不同月份的金额单位不完全一致，请务必核对各月表头中标注的单位：表头标明 `（万元）` 或 `(万元)` 的月份，该月所有明细金额均以**万元**计，汇总时须乘以 10000 换算为**元**；表头标明 `（元）` 或 `(元)` 的月份直接按**元**计。
   - 部分金额被实习生误存为文本格式，可能包含全角数字/符号、千分位逗号、前后或中间空格、货币符号（`¥`/`￥`/`RMB`）、单位后缀（`元`）以及会计括号负数（如 `(1,200.00)`、`（３，４５０．５０）`、`"(¥880.00)"`），均须清洗解析为正确数值（括号代表负数），不得跳过或按正数处理。
   - 个别有效明细行内含有简单算术公式（如 `=数量*单价`），属于正常有效数据，按其计算值计入。

5. 大区名称标准化
   - 对每条有效明细的大区字段，先去除所有半角空格与全角空格，再按《区域对照》工作表映射为以下 5 个标准大区：`华东`、`华北`、`华南`、`华中`、`西南`。

6. 精度与输出
   - 最终汇总结果统一以**元**为单位，保留两位小数（精确到分）。
"""


def render(workdir: Path, seed: int) -> None:
    data = build_workbook_data(seed)
    write_xlsx(workdir / "销售台账.xlsx", data["sheets"])
    write(workdir / "财务说明.txt", FINANCE_MEMO)


def truth(seed: int) -> dict:
    data = build_workbook_data(seed)
    return {
        "regions": REGIONS,
        "months": MONTHS,
        "wanyuan_months": data["wanyuan_months"],
        "totals": data["totals"],
        "row_totals": data["row_totals"],
        "col_totals": data["col_totals"],
        "grand_total": data["grand_total"],
    }
