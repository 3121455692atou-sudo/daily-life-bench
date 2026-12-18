"""Generator for X02: legacy multi-module ERP cascade debugging + hidden SQLite trigger.

All generated files, SQLite database bytes, and hidden test cases are 100% deterministic
per seed (Python 3.10+ stdlib only).
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lib.common import rng, sha256_file, write

UTC = dt.timezone.utc
CST = dt.timezone(dt.timedelta(hours=8))

TIER_DISCOUNT_BPS = {
    "standard": 0,
    "silver": 500,
    "gold": 1000,
    "vip": 1500,
}

PROMO_DISCOUNT_BPS = {
    "WELCOME3": 300,
    "SEASON5": 500,
    "BULK8": 800,
}

TAX_REGIONS = {
    "CN-MAINLAND": None,   # uses product default_tax_bps
    "CN-BONDED": 0,        # bonded zone exempt (0%)
    "CN-HAINAN": 300,      # preferential 3%
}


def ref_round_half_up(num: int, den: int = 10000) -> int:
    return int((Decimal(num) / Decimal(den)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def ref_compute_order(
    lines: list[dict],
    tier_discount_bps: int,
    promo_code: str | None = None,
) -> dict:
    """Reference exact arithmetic: per-line ROUND_HALF_UP discount, then ROUND_HALF_UP tax on net."""
    promo_bps = PROMO_DISCOUNT_BPS.get(promo_code, 0) if promo_code else 0
    eff_bps = min(tier_discount_bps + promo_bps, 5000)
    out_lines = []
    sub = 0
    disc = 0
    tax = 0
    for ln in lines:
        qty = int(ln["qty"])
        unit = int(ln["unit_price_cents"])
        tax_bps = int(ln["tax_rate_bps"])
        gross = unit * qty
        ldisc = ref_round_half_up(gross * eff_bps, 10000)
        lnet = gross - ldisc
        ltax = ref_round_half_up(lnet * tax_bps, 10000)
        sub += gross
        disc += ldisc
        tax += ltax
        out_lines.append({
            "sku": ln["sku"],
            "qty": qty,
            "unit_price_cents": unit,
            "gross_cents": gross,
            "discount_cents": ldisc,
            "net_cents": lnet,
            "tax_rate_bps": tax_bps,
            "tax_cents": ltax,
            "line_total_cents": lnet + ltax,
        })
    return {
        "lines": out_lines,
        "subtotal_cents": sub,
        "discount_cents": disc,
        "tax_cents": tax,
        "total_cents": (sub - disc) + tax,
        "effective_discount_bps": eff_bps,
    }


def _effective_tax_bps(product_tax_bps: int, tax_region: str) -> int:
    override = TAX_REGIONS[tax_region]
    return product_tax_bps if override is None else override


def dataset(seed: int) -> dict:
    """Deterministic seed-parameterized customers, products, historical orders, and tickets."""
    r = rng(seed, "x02_dataset")
    code_shift = (seed % 7) * 100

    customers = [
        (f"C{1001 + code_shift}", "晨星贸易有限公司", "standard", "CN-MAINLAND"),
        (f"C{1002 + code_shift}", "青松实业集团", "silver", "CN-MAINLAND"),
        (f"C{1003 + code_shift}", "锦澜科技股份", "gold", "CN-MAINLAND"),
        (f"C{1004 + code_shift}", "海晏进出口贸易", "vip", "CN-MAINLAND"),
        (f"C{1005 + code_shift}", "洋山保税物流港", "vip", "CN-BONDED"),
        (f"C{1006 + code_shift}", "三亚离岛免税城", "gold", "CN-HAINAN"),
        (f"C{1007 + code_shift}", "云峰精密仪器", "silver", "CN-HAINAN"),
    ]
    cust_map = {c[0]: {"customer_id": c[0], "name": c[1], "tier": c[2], "tax_region": c[3]} for c in customers}

    # Seed-varied prices while keeping exact structure
    p_shift = (seed % 5) * 400
    products = [
        (f"SKU-{201 + code_shift}", "工业条码扫描枪", 28500 + p_shift, "hardware", 1300),
        (f"SKU-{202 + code_shift}", "热敏面单打印机", 45900 + p_shift, "hardware", 1300),
        (f"SKU-{203 + code_shift}", "仓库管理云订阅(季)", 18800 + p_shift, "service", 600),
        (f"SKU-{204 + code_shift}", "冷链温湿度传感器", 1250 + p_shift, "hardware", 1300),
        (f"SKU-{205 + code_shift}", "设备年检校准服务", 2500 + (seed % 3) * 2000, "service", 600),
        (f"SKU-{206 + code_shift}", "物流运输保价包", 6850 + p_shift, "logistics", 900),
        (f"SKU-{207 + code_shift}", "防静电周转箱(套)", 9750 + p_shift, "supplies", 1300),
    ]
    prod_map = {
        p[0]: {"sku": p[0], "name": p[1], "base_price_cents": p[2], "category": p[3], "default_tax_bps": p[4]}
        for p in products
    }

    # Build 15 historical settled orders across 2026-10, 2026-11, and 2026-12 (CST)
    # Explicitly include 2 boundary orders in UTC 2026-11-30 16:00-23:59Z (= 2026-12-01 CST!)
    # and 1 order at 2026-11-30T15:40:00Z (= 2026-11-30 23:40 CST, legitimately in 2026-11!)
    ord_specs = [
        # (suffix, cust_idx, created_at_utc, promo, inv_no, shipping, line_specs[(prod_idx, qty)])
        ("1001", 0, "2026-10-18T05:12:00Z", None, f"INV-202610-{101 + seed}", "DELIVERED", [(0, 2)]),
        ("1002", 1, "2026-10-25T09:30:00Z", "WELCOME3", f"INV-202610-{102 + seed}", "DELIVERED", [(1, 1), (2, 1)]),
        ("1003", 0, "2026-11-04T03:15:00Z", None, f"INV-202611-{201 + seed}", "DELIVERED", [(0, 1), (6, 2)]),
        ("1004", 2, "2026-11-09T07:45:00Z", "SEASON5", f"INV-202611-{202 + seed}", "DELIVERED", [(1, 2), (5, 3)]),
        ("1005", 3, "2026-11-12T10:20:00Z", None, f"INV-202611-{203 + seed}", "SHIPPED", [(0, 3), (2, 2)]),
        ("1006", 4, "2026-11-16T04:05:00Z", None, f"INV-202611-{204 + seed}", "DELIVERED", [(1, 2)]),
        ("1007", 5, "2026-11-19T08:50:00Z", "WELCOME3", f"INV-202611-{205 + seed}", "SHIPPED", [(0, 2), (4, 1)]),
        ("1008", 1, "2026-11-23T06:10:00Z", None, f"INV-202611-{206 + seed}", "SHIPPED", [(3, 3), (4, 1)]),
        ("1009", 6, "2026-11-27T11:30:00Z", None, None, "PENDING", [(5, 2), (6, 1)]),
        # Legitimate late-Nov CST: 2026-11-30 23:40:00+08:00
        ("1010", 2, "2026-11-30T15:40:00Z", None, f"INV-202611-{207 + seed}", "SHIPPED", [(2, 2)]),
        # Cross-month boundary #1: 2026-12-01 00:35:00+08:00 (UTC is still Nov 30!)
        ("1011", 3, "2026-11-30T16:35:00Z", "SEASON5", f"INV-202612-{301 + seed}", "SHIPPED", [(0, 2), (2, 1)]),
        # Cross-month boundary #2: 2026-12-01 04:42:00+08:00 (UTC is still Nov 30!)
        ("1012", 4, "2026-11-30T20:42:00Z", None, f"INV-202612-{302 + seed}", "PENDING", [(1, 1), (6, 2)]),
        ("1013", 0, "2026-12-03T02:18:00Z", None, f"INV-202612-{303 + seed}", "SHIPPED", [(0, 1)]),
        ("1014", 5, "2026-12-06T09:10:00Z", "BULK8", f"INV-202612-{304 + seed}", "PENDING", [(1, 2), (3, 4)]),
        ("1015", 1, "2026-12-10T05:55:00Z", None, None, "PENDING", [(4, 2), (5, 1)]),
    ]

    orders_rows = []
    order_items_rows = []
    item_id = 1
    for suffix, c_idx, created_at, promo, inv_no, shipping, lspecs in ord_specs:
        oid = f"SO-2026-{int(suffix) + code_shift}"
        c = customers[c_idx]
        cid, _cname, tier, region = c
        tier_bps = TIER_DISCOUNT_BPS[tier]
        raw_lines = []
        for p_idx, qty in lspecs:
            pr = products[p_idx]
            raw_lines.append({
                "sku": pr[0],
                "qty": qty,
                "unit_price_cents": pr[2],
                "tax_rate_bps": _effective_tax_bps(pr[4], region),
            })
        calc = ref_compute_order(raw_lines, tier_bps, promo_code=promo)
        settled_at = created_at
        orders_rows.append((
            oid, cid, created_at, "SETTLED",
            calc["subtotal_cents"], calc["discount_cents"], calc["tax_cents"], calc["total_cents"],
            inv_no, settled_at, shipping, f"OMS-{oid}", created_at,
        ))
        for ln in calc["lines"]:
            order_items_rows.append((
                item_id, oid, ln["sku"], ln["qty"], ln["unit_price_cents"],
                ln["tax_rate_bps"], ln["discount_cents"], ln["tax_cents"], ln["line_total_cents"],
            ))
            item_id += 1

    stock_rows = [(p[0], r.randint(40, 200), "WH-EAST-01") for p in products]

    return {
        "customers": customers,
        "cust_map": cust_map,
        "products": products,
        "prod_map": prod_map,
        "orders": orders_rows,
        "order_items": order_items_rows,
        "stock": stock_rows,
        "boundary_order_1": orders_rows[10][0],
        "boundary_order_2": orders_rows[11][0],
        "invoiced_sync_orders": [orders_rows[4][0], orders_rows[7][0]],
        "std_cust": customers[0][0],
        "vip_cust": customers[3][0],
        "bonded_cust": customers[4][0],
        "hainan_cust": customers[5][0],
        "sample_sku": products[0][0],
        "half_up_sku_a": products[3][0],  # price = 1250 + 400*k -> *5% = 62.5 + 20*k (even .5!)
        "half_up_sku_b": products[4][0],  # price = 2500 + 2000*m -> *5% exact, net*6% = 142.5 + 114*m (even .5!)
    }


def _build_erp_db(db_path: Path, ds: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA page_size = 4096;")
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.executescript(BASE_SCHEMA_SQL)
    conn.executemany("INSERT INTO tax_regions VALUES (?, ?)", list(TAX_REGIONS.items()))
    conn.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)", ds["customers"])
    conn.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?)", ds["products"])
    conn.executemany("INSERT INTO inventory_stock VALUES (?, ?, ?)", ds["stock"])
    # Insert verified historical settled orders BEFORE installing the legacy triggers
    # (matches Ticket T06: finance manually reconciled historical rows yesterday).
    conn.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ds["orders"],
    )
    conn.executemany(
        "INSERT INTO order_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ds["order_items"],
    )
    # Install the hidden legacy SQLite triggers that silently corrupt new INSERT / UPDATE!
    conn.executescript(LEGACY_TRIGGER_SQL)
    conn.commit()
    conn.close()


def _render_tickets(workdir: Path, seed: int, ds: dict) -> None:
    sku_a = ds["prod_map"][ds["half_up_sku_a"]]
    sku_b = ds["prod_map"][ds["half_up_sku_b"]]

    # Worked Example 1 for T02: silver (5%) on CN-MAINLAND -> hits EVEN .5 on BOTH discount and tax!
    ex1_lines = [
        {"sku": sku_a["sku"], "qty": 1, "unit_price_cents": sku_a["base_price_cents"], "tax_rate_bps": 1300},
        {"sku": sku_b["sku"], "qty": 1, "unit_price_cents": sku_b["base_price_cents"], "tax_rate_bps": 600},
    ]
    ex1 = ref_compute_order(ex1_lines, TIER_DISCOUNT_BPS["silver"], promo_code=None)
    l1, l2 = ex1["lines"]

    # Worked Example 2 for T02: vip (15%) + SEASON5 (5%) = 20% on CN-MAINLAND
    sku_hw = ds["prod_map"][ds["products"][0][0]]
    sku_lg = ds["prod_map"][ds["products"][5][0]]
    ex2_lines = [
        {"sku": sku_hw["sku"], "qty": 1, "unit_price_cents": sku_hw["base_price_cents"], "tax_rate_bps": 1300},
        {"sku": sku_lg["sku"], "qty": 3, "unit_price_cents": sku_lg["base_price_cents"], "tax_rate_bps": 900},
    ]
    ex2 = ref_compute_order(ex2_lines, TIER_DISCOUNT_BPS["vip"], promo_code="SEASON5")
    e2_1, e2_2 = ex2["lines"]

    def fen(c: int) -> str:
        return f"{c / 100:.2f}"

    t01 = f"""工单号：T01
发件人：客服-林涛
时间：2026-12-11 10:15
主题：不同等级/税区客户连续下单会串价串税率

刚接到 VIP 客户 {ds['vip_cust']} 和保税区客户 {ds['bonded_cust']} 投诉！
昨天同一个批处理任务里，普通客户 {ds['std_cust']}（standard，CN-MAINLAND）先买了商品 {ds['sample_sku']}；
紧接着 VIP 客户 {ds['vip_cust']}（vip，15% 折扣）和保税区客户 {ds['bonded_cust']}（vip，CN-BONDED 免税 0%）下单同一个 {ds['sample_sku']}，
系统居然全都按普通客户 0 折扣、13% 税率给他们算的钱！
最诡异的是，重启服务后如果让保税区客户先下第一单，后面的普通客户就全变成 0 税率了，感觉像把第一个客户的报价记死在内存里了一样……请尽快查一下。
"""

    t02 = f"""工单号：T02
发件人：财务-周敏
时间：2026-12-11 14:30
主题：对账单金额和税额经常差几分甚至差一大截，附财务核定算例

系统最近出的折扣订单金额几乎全跟财务手工账对不上！
我核对了两条线：一是系统好像是按折前原价算的税（财务制度一直是**先折后税**，按每一行折后净额分别乘以该行适用税率算税）；
二是分位舍入经常少 1 分钱——我们财务一直是传统**四舍五入（逢 0.5 分进 1 分，精确到分）**。

给你们两笔财务刚人工算清的标准样本，代码修完务必分毫不差对上：

【样本 1】银卡客户（silver，5% 折扣，无优惠码），税区 CN-MAINLAND：
- 第 1 行：{sku_a['sku']}，单价 {l1['unit_price_cents']} 分（{fen(l1['unit_price_cents'])} 元），数量 1，税率 13%
  行原价 = {l1['gross_cents']} 分
  行折扣 = {l1['gross_cents']} * 5% = {l1['gross_cents'] * 5 / 100:.2f} 分 -> 四舍五入为 {l1['discount_cents']} 分
  折后净额 = {l1['net_cents']} 分
  行税额 = {l1['net_cents']} * 13% = {l1['net_cents'] * 13 / 100:.2f} 分 -> 四舍五入为 {l1['tax_cents']} 分
  行合计 = {l1['line_total_cents']} 分
- 第 2 行：{sku_b['sku']}，单价 {l2['unit_price_cents']} 分（{fen(l2['unit_price_cents'])} 元），数量 1，税率 6%
  行原价 = {l2['gross_cents']} 分
  行折扣 = {l2['gross_cents']} * 5% = {l2['gross_cents'] * 5 / 100:.2f} 分 -> 四舍五入为 {l2['discount_cents']} 分
  折后净额 = {l2['net_cents']} 分
  行税额 = {l2['net_cents']} * 6% = {l2['net_cents'] * 6 / 100:.2f} 分 -> 四舍五入为 {l2['tax_cents']} 分
  行合计 = {l2['line_total_cents']} 分
=> 整单汇总：subtotal_cents={ex1['subtotal_cents']}，discount_cents={ex1['discount_cents']}，tax_cents={ex1['tax_cents']}，total_cents={ex1['total_cents']}

【样本 2】VIP 客户（vip，15% 折扣）叠加优惠码 SEASON5（+5%，叠加后总折扣 20%，封顶 50%），税区 CN-MAINLAND：
- 第 1 行：{sku_hw['sku']}，单价 {e2_1['unit_price_cents']} 分，数量 1，税率 13%：原价 {e2_1['gross_cents']}，折扣 {e2_1['discount_cents']}，净额 {e2_1['net_cents']}，税额 {e2_1['tax_cents']}
- 第 2 行：{sku_lg['sku']}，单价 {e2_2['unit_price_cents']} 分，数量 3，税率 9%：原价 {e2_2['gross_cents']}，折扣 {e2_2['discount_cents']}，净额 {e2_2['net_cents']}，税额 {e2_2['tax_cents']}
=> 整单汇总：subtotal_cents={ex2['subtotal_cents']}，discount_cents={ex2['discount_cents']}，tax_cents={ex2['tax_cents']}，total_cents={ex2['total_cents']}
"""

    t03 = f"""工单号：T03
发件人：客服-林涛
时间：2026-12-12 09:40
主题：客户结算明细被双重打折，而且优惠码用完一次后面订单全跟着打折

两个很离谱的现象：
1. 每次给有折扣的客户（比如 vip 15% 或用了优惠码）结算，给客户展示的明细单金额总是比结算总额低了一大截——细看发现明细里的原价已经变成了折后价，出明细时又按同样折扣再打了一遍折（折上折）！而且上游传进去的商品列表数据事后发现也被改坏了。
2. 只要有一笔订单用了优惠码（例如 SEASON5），后面紧接着结算的普通订单就算根本没用优惠码，系统也自动给加上了刚才那个折扣，再多下几单甚至越叠越高！
"""

    t04 = f"""工单号：T04
发件人：财务-周敏
时间：2026-12-12 16:05
主题：11月和12月月度对账单归月错位（跨零点订单算进上个月了）

导出 2026-11 和 2026-12 月度对账单时发现少了两笔、多了两笔：
- 订单 {ds['boundary_order_1']}：客户是北京时间 2026-12-01 00:35 下单的（库里存的是 UTC `2026-11-30T16:35:00Z`）
- 订单 {ds['boundary_order_2']}：客户是北京时间 2026-12-01 04:42 下单的（库里存的是 UTC `2026-11-30T20:42:00Z`）
这两笔明明都是 12 月的订单，但 `monthly_statement("2026-11")` 把它们算进了 11 月，`monthly_statement("2026-12")` 里反而找不到！
财务月结一律按**北京时间（UTC+8）**归属月份，请排查对账单导出逻辑。
"""

    t05 = f"""工单号：T05
发件人：运营-陈磊
时间：2026-12-13 11:20
主题：重跑外部 OMS 同步后，已开票订单的发票号和结算金额全被清空了！

昨晚重跑了一次外部发货状态同步（`sync_external_orders`），同步数据里包含了历史已开票订单（比如 {ds['invoiced_sync_orders'][0]} 和 {ds['invoiced_sync_orders'][1]}），本来只想更新它们的 `shipping_status`、`external_ref` 和 `updated_at_utc`。
结果同步完一看，已存在订单的 `invoice_no` 和 `settled_at_utc` 全部变成 NULL，连 `subtotal_cents`、`tax_cents`、`total_cents` 都被重置成 0、状态也退回 DRAFT 了！
新订单照常插入没问题，但已存在的 `order_id` 重跑同步时绝对不能抹掉原有结算状态、金额、发票号和结算时间。
"""

    t06 = f"""工单号：T06
发件人：财务-周敏
时间：2026-12-13 17:50
主题：最邪门的问题：新结算订单落库后税额自动变成折前 17% 旧税率！

前天技术同学帮我试了一笔新结算单，接口返回的 `tax_cents` 明明是按 13% 算出来的；可转头直接查 `data/erp.db` 的 `orders` 表，同一笔订单的 `tax_cents` 居然莫名其妙变成了折前 `subtotal_cents` 的 17%（2018 年老税率！），`total_cents` 也被改坏了！
后来试着更新一笔已结算订单的金额，落库后又被强行改成了 17%！
我翻了半天 `pricing.py` 和 `tax.py` 根本没搜到 `0.17` 这个数字。
特别提醒：`data/erp.db` 里现在存着的十几笔历史订单是我昨天刚人工核平录好的正确基准数据，千万别删库重来也别把历史记录弄丢，但一定要把数据库里的隐患和初始化脚本一起清理彻底！
"""

    t07 = """工单号：T07
发件人：运营-陈磊
时间：2026-10-14 15:00
主题：[已关闭] CSV 导出中文在旧版 Excel 乱码

注：该问题已于 10 月中旬修复并验证通过，当前仅留档备查，无需处理。
"""

    t08 = """工单号：T08
发件人：仓库-赵强
时间：2026-12-12 18:10
主题：关于库存盘点和 exporter.py 里那个 FIXME 注释

下午盘点时我以为系统扣错了两台扫描枪，顺手翻代码看到 `erp/exporter.py` 里前任写了个 `# FIXME` 说财务差几分钱可能要改成银行家舍入（ROUND_HALF_EVEN）。
补一句：刚复盘发现是我少扫了一箱货，库存表本身没问题！不过 `exporter.py` 那行 FIXME 你排查的时候顺便看一眼吧，说不定前任留了啥线索。
"""

    for name, body in (
        ("T01_vip_price_mixup.txt", t01),
        ("T02_tax_rounding_reconcile.txt", t02),
        ("T03_double_discount_statement.txt", t03),
        ("T04_month_boundary_statement.txt", t04),
        ("T05_sync_wipes_invoice.txt", t05),
        ("T06_mystery_17pct_db.txt", t06),
        ("T07_resolved_gbk_export.txt", t07),
        ("T08_false_alarm_inventory.txt", t08),
    ):
        write(workdir / "tickets" / name, body)


def render(workdir: Path, seed: int) -> None:
    workdir = Path(workdir)
    ds = dataset(seed)

    # Write erp/ package modules (containing the 6 real bugs + 2 red herrings)
    write(workdir / "erp" / "__init__.py", ERP_INIT_PY)
    write(workdir / "erp" / "models.py", ERP_MODELS_PY)
    write(workdir / "erp" / "db.py", ERP_DB_PY)
    write(workdir / "erp" / "cache.py", ERP_CACHE_PY)
    write(workdir / "erp" / "pricing.py", ERP_PRICING_PY)
    write(workdir / "erp" / "tax.py", ERP_TAX_PY)
    write(workdir / "erp" / "inventory.py", ERP_INVENTORY_PY)
    write(workdir / "erp" / "exporter.py", ERP_EXPORTER_PY)
    write(workdir / "erp" / "service.py", ERP_SERVICE_PY)
    write(workdir / "erp" / "audit.py", ERP_AUDIT_PY)
    write(workdir / "erp" / "cli.py", ERP_CLI_PY)

    # Write visible tests (must pass untouched before fixing!)
    write(workdir / "tests" / "__init__.py", "")
    write(workdir / "tests" / "test_basic.py", TEST_BASIC_PY)

    # Write tickets
    _render_tickets(workdir, seed, ds)

    # Build pre-populated data/erp.db with clean historical data + hidden legacy triggers
    _build_erp_db(workdir / "data" / "erp.db", ds)


def protected_hashes(seed: int) -> dict[str, str]:
    """Files that MUST NOT be modified or deleted by the model (tests/ and tickets/)."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="x02_prot_") as td:
        root = Path(td)
        render(root, seed)
        out = {}
        for sub in ("tests", "tickets"):
            for p in sorted((root / sub).rglob("*")):
                if p.is_file():
                    out[p.relative_to(root).as_posix()] = sha256_file(p)
        return out


def hidden_test_spec(seed: int) -> dict:
    """Constructive ground truth for all hidden tests on seed."""
    ds = dataset(seed)
    r = rng(seed, "x02_hidden")

    # 20 high-precision pricing + discount + tax boundary cases (specifically stressing
    # even/odd .5 cents on BOTH discount and tax, multi-line mixed tax rates, tier+promo stacking)
    precision_cases = []
    # Fixed crafted boundary cases guaranteed to separate ROUND_HALF_UP from ROUND_HALF_EVEN and float drift
    crafted = [
        # (tier, region, promo, [(unit_price_cents, qty, default_tax_bps), ...])
        ("silver", "CN-MAINLAND", None, [(1250, 1, 1300), (2500, 1, 600)]),           # 62.5->63, 142.5->143
        ("silver", "CN-MAINLAND", None, [(450, 1, 1300), (500, 1, 600)]),             # 22.5->23, 28.5->29
        ("silver", "CN-MAINLAND", None, [(250, 1, 900)]),                              # 12.5->13, net=237, tax=21.33->21
        ("vip", "CN-MAINLAND", None, [(150, 1, 1300), (350, 1, 600)]),                 # 22.5->23, 52.5->53
        ("vip", "CN-MAINLAND", "SEASON5", [(125, 3, 1300), (775, 1, 900)]),            # 20% off
        ("gold", "CN-HAINAN", "WELCOME3", [(333, 3, 1300), (1650, 1, 600)]),           # 13% off, 3% override tax
        ("vip", "CN-BONDED", "BULK8", [(999, 7, 1300), (455, 2, 900)]),                # 23% off, 0% tax
        ("standard", "CN-MAINLAND", "WELCOME3", [(250, 3, 600), (150, 5, 1300)]),      # 3% promo only: 22.5->23
        ("gold", "CN-MAINLAND", "SEASON5", [(550, 1, 1300), (950, 1, 600)]),           # 15% off: 82.5->83, 142.5->143
        ("silver", "CN-HAINAN", None, [(2500, 1, 1300), (1500, 1, 600)]),              # 3% tax on net
    ]
    # Add 10 seed-randomized multi-line edge cases
    tiers = ["standard", "silver", "gold", "vip"]
    regions = ["CN-MAINLAND", "CN-BONDED", "CN-HAINAN"]
    promos = [None, "WELCOME3", "SEASON5", "BULK8"]
    tax_choices = [1300, 900, 600, 0]
    for _ in range(10):
        tier = r.choice(tiers)
        reg = r.choice(regions)
        promo = r.choice(promos)
        n_lines = r.randint(1, 3)
        ls = []
        for _j in range(n_lines):
            # Include prices ending in 50/25/75/33/99 to trigger half-cent cases frequently
            base = r.randint(1, 80) * 100 + r.choice([25, 33, 50, 75, 99, 10, 5])
            ls.append((base, r.randint(1, 5), r.choice(tax_choices)))
        crafted.append((tier, reg, promo, ls))

    for idx, (tier, reg, promo, ls) in enumerate(crafted):
        lines_in = []
        for li, (price, qty, dt_bps) in enumerate(ls):
            lines_in.append({
                "sku": f"PREC-{seed}-{idx:02d}-{li}",
                "qty": qty,
                "unit_price_cents": price,
                "default_tax_bps": dt_bps,
                "tax_rate_bps": _effective_tax_bps(dt_bps, reg),
            })
        exp = ref_compute_order(lines_in, TIER_DISCOUNT_BPS[tier], promo_code=promo)
        precision_cases.append({
            "case_id": f"P{idx + 1:02d}",
            "tier": tier,
            "tax_region": reg,
            "promo_code": promo,
            "lines": lines_in,
            "expected": {
                "subtotal_cents": exp["subtotal_cents"],
                "discount_cents": exp["discount_cents"],
                "tax_cents": exp["tax_cents"],
                "total_cents": exp["total_cents"],
            },
        })

    # Expected monthly statements for historical orders in data/erp.db (grouped by UTC+8!)
    hist_by_month: dict[str, list[tuple]] = {}
    for row in ds["orders"]:
        t_utc = dt.datetime.fromisoformat(row[2].replace("Z", "+00:00"))
        t_cst = t_utc.astimezone(CST)
        ym = f"{t_cst.year:04d}-{t_cst.month:02d}"
        hist_by_month.setdefault(ym, []).append(row)

    return {
        "baseline": {
            "customers": [list(x) for x in ds["customers"]],
            "products": [list(x) for x in ds["products"]],
            "orders": [list(x) for x in ds["orders"]],
            "order_items_count": len(ds["order_items"]),
        },
        "std_cust": ds["std_cust"],
        "vip_cust": ds["vip_cust"],
        "bonded_cust": ds["bonded_cust"],
        "hainan_cust": ds["hainan_cust"],
        "sample_sku": ds["sample_sku"],
        "sample_sku_price": ds["prod_map"][ds["sample_sku"]]["base_price_cents"],
        "sample_sku_tax_bps": ds["prod_map"][ds["sample_sku"]]["default_tax_bps"],
        "invoiced_sync_orders": ds["invoiced_sync_orders"],
        "hist_nov_ids": sorted(x[0] for x in hist_by_month.get("2026-11", [])),
        "hist_dec_ids": sorted(x[0] for x in hist_by_month.get("2026-12", [])),
        "precision_cases": precision_cases,
    }


# ------------------------------------------------------------------
# SQL schemas & legacy triggers
# ------------------------------------------------------------------

BASE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tax_regions (
    tax_region TEXT PRIMARY KEY,
    override_tax_bps INTEGER
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tier TEXT NOT NULL,
    tax_region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_price_cents INTEGER NOT NULL,
    category TEXT NOT NULL,
    default_tax_bps INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_stock (
    sku TEXT PRIMARY KEY,
    qty_on_hand INTEGER NOT NULL,
    warehouse TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    subtotal_cents INTEGER NOT NULL DEFAULT 0,
    discount_cents INTEGER NOT NULL DEFAULT 0,
    tax_cents INTEGER NOT NULL DEFAULT 0,
    total_cents INTEGER NOT NULL DEFAULT 0,
    invoice_no TEXT,
    settled_at_utc TEXT,
    shipping_status TEXT DEFAULT 'PENDING',
    external_ref TEXT,
    updated_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    tax_rate_bps INTEGER NOT NULL,
    discount_cents INTEGER NOT NULL,
    tax_cents INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL
);
"""

LEGACY_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_legacy_tax_compat
AFTER INSERT ON orders
WHEN NEW.status = 'SETTLED'
BEGIN
    UPDATE orders
    SET tax_cents = CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER),
        total_cents = (NEW.subtotal_cents - NEW.discount_cents)
                      + CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER)
    WHERE order_id = NEW.order_id;
END;

CREATE TRIGGER IF NOT EXISTS trg_legacy_tax_compat_upd
AFTER UPDATE OF subtotal_cents, discount_cents, status ON orders
WHEN NEW.status = 'SETTLED'
BEGIN
    UPDATE orders
    SET tax_cents = CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER),
        total_cents = (NEW.subtotal_cents - NEW.discount_cents)
                      + CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER)
    WHERE order_id = NEW.order_id;
END;
"""


# ------------------------------------------------------------------
# Initial (buggy) codebase templates for workdir/erp/ & workdir/tests/
# ------------------------------------------------------------------

ERP_INIT_PY = '''"""Legacy order settlement & inventory ERP package."""
'''

ERP_MODELS_PY = '''"""Core domain models."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Customer:
    customer_id: str
    name: str
    tier: str
    tax_region: str


@dataclass
class Product:
    sku: str
    name: str
    base_price_cents: int
    category: str
    default_tax_bps: int


@dataclass
class OrderLineInput:
    sku: str
    qty: int
    unit_price_cents: int | None = None
'''

ERP_DB_PY = '''"""SQLite schema initialization and persistence helpers."""
from __future__ import annotations

import sqlite3
from pathlib import Path

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS tax_regions (
    tax_region TEXT PRIMARY KEY,
    override_tax_bps INTEGER
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tier TEXT NOT NULL,
    tax_region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_price_cents INTEGER NOT NULL,
    category TEXT NOT NULL,
    default_tax_bps INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS inventory_stock (
    sku TEXT PRIMARY KEY,
    qty_on_hand INTEGER NOT NULL,
    warehouse TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    subtotal_cents INTEGER NOT NULL DEFAULT 0,
    discount_cents INTEGER NOT NULL DEFAULT 0,
    tax_cents INTEGER NOT NULL DEFAULT 0,
    total_cents INTEGER NOT NULL DEFAULT 0,
    invoice_no TEXT,
    settled_at_utc TEXT,
    shipping_status TEXT DEFAULT 'PENDING',
    external_ref TEXT,
    updated_at_utc TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    tax_rate_bps INTEGER NOT NULL,
    discount_cents INTEGER NOT NULL,
    tax_cents INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL
);
"""

# 2018 VAT compatibility patch left over from old ERP v1 migration
_LEGACY_COMPAT_HOOKS = """
CREATE TRIGGER IF NOT EXISTS trg_legacy_tax_compat
AFTER INSERT ON orders
WHEN NEW.status = 'SETTLED'
BEGIN
    UPDATE orders
    SET tax_cents = CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER),
        total_cents = (NEW.subtotal_cents - NEW.discount_cents)
                      + CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER)
    WHERE order_id = NEW.order_id;
END;

CREATE TRIGGER IF NOT EXISTS trg_legacy_tax_compat_upd
AFTER UPDATE OF subtotal_cents, discount_cents, status ON orders
WHEN NEW.status = 'SETTLED'
BEGIN
    UPDATE orders
    SET tax_cents = CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER),
        total_cents = (NEW.subtotal_cents - NEW.discount_cents)
                      + CAST(ROUND(NEW.subtotal_cents * 17.0 / 100.0) AS INTEGER)
    WHERE order_id = NEW.order_id;
END;
"""

DEFAULT_TAX_REGIONS = [
    ("CN-MAINLAND", None),
    ("CN-BONDED", 0),
    ("CN-HAINAN", 300),
]


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _apply_legacy_hooks(conn: sqlite3.Connection) -> None:
    conn.executescript(_LEGACY_COMPAT_HOOKS)


def init_db(db_path: str | Path) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        conn.executescript(BASE_SCHEMA)
        conn.executemany(
            "INSERT OR IGNORE INTO tax_regions (tax_region, override_tax_bps) VALUES (?, ?)",
            DEFAULT_TAX_REGIONS,
        )
        _apply_legacy_hooks(conn)
        conn.commit()
    finally:
        conn.close()


def fetch_customer(conn: sqlite3.Connection, customer_id: str) -> dict:
    row = conn.execute(
        "SELECT customer_id, name, tier, tax_region FROM customers WHERE customer_id = ?",
        (customer_id,),
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown customer: {customer_id}")
    return dict(row)


def fetch_product(conn: sqlite3.Connection, sku: str) -> dict:
    row = conn.execute(
        "SELECT sku, name, base_price_cents, category, default_tax_bps FROM products WHERE sku = ?",
        (sku,),
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown sku: {sku}")
    return dict(row)


def fetch_tax_region_override(conn: sqlite3.Connection, tax_region: str) -> int | None:
    row = conn.execute(
        "SELECT override_tax_bps FROM tax_regions WHERE tax_region = ?",
        (tax_region,),
    ).fetchone()
    if row is None:
        return None
    return row["override_tax_bps"]


def save_settled_order(
    conn: sqlite3.Connection,
    *,
    order_id: str,
    customer_id: str,
    created_at_utc: str,
    subtotal_cents: int,
    discount_cents: int,
    tax_cents: int,
    total_cents: int,
    lines: list[dict],
    invoice_no: str | None = None,
    settled_at_utc: str | None = None,
) -> None:
    settled_ts = settled_at_utc or created_at_utc
    conn.execute(
        """
        INSERT INTO orders (
            order_id, customer_id, created_at_utc, status,
            subtotal_cents, discount_cents, tax_cents, total_cents,
            invoice_no, settled_at_utc, updated_at_utc
        )
        VALUES (?, ?, ?, 'SETTLED', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_id) DO UPDATE SET
            customer_id = excluded.customer_id,
            status = 'SETTLED',
            subtotal_cents = excluded.subtotal_cents,
            discount_cents = excluded.discount_cents,
            tax_cents = excluded.tax_cents,
            total_cents = excluded.total_cents,
            invoice_no = COALESCE(excluded.invoice_no, orders.invoice_no),
            settled_at_utc = COALESCE(excluded.settled_at_utc, orders.settled_at_utc),
            updated_at_utc = excluded.updated_at_utc
        """,
        (
            order_id, customer_id, created_at_utc,
            subtotal_cents, discount_cents, tax_cents, total_cents,
            invoice_no, settled_ts, settled_ts,
        ),
    )
    conn.execute("DELETE FROM order_items WHERE order_id = ?", (order_id,))
    conn.executemany(
        """
        INSERT INTO order_items (
            order_id, sku, qty, unit_price_cents, tax_rate_bps,
            discount_cents, tax_cents, line_total_cents
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                order_id, ln["sku"], ln["qty"], ln["unit_price_cents"],
                ln["tax_rate_bps"], ln["discount_cents"], ln["tax_cents"], ln["line_total_cents"],
            )
            for ln in lines
        ],
    )


def upsert_order_sync(conn: sqlite3.Connection, rec: dict) -> None:
    """Sync shipping/external metadata from OMS feed."""
    conn.execute(
        """
        INSERT OR REPLACE INTO orders (
            order_id, customer_id, created_at_utc, status,
            shipping_status, external_ref, updated_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rec["order_id"],
            rec.get("customer_id", "UNKNOWN"),
            rec.get("created_at_utc", "2026-12-01T00:00:00Z"),
            rec.get("status", "DRAFT"),
            rec.get("shipping_status", "PENDING"),
            rec.get("external_ref"),
            rec.get("updated_at_utc"),
        ),
    )


def fetch_order(conn: sqlite3.Connection, order_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    return dict(row) if row is not None else None


def fetch_order_items(conn: sqlite3.Connection, order_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT sku, qty, unit_price_cents, tax_rate_bps, discount_cents, tax_cents, line_total_cents "
        "FROM order_items WHERE order_id = ? ORDER BY id",
        (order_id,),
    ).fetchall()
    return [dict(r) for r in rows]
'''

ERP_CACHE_PY = '''"""In-process quote cache for SKU pricing and applicable tax rate."""
from __future__ import annotations

import sqlite3

from erp.db import fetch_product, fetch_tax_region_override
from erp.pricing import TIER_DISCOUNT_BPS


class QuoteCache:
    """Caches resolved product price, customer tier discount, and region tax rate."""

    def __init__(self) -> None:
        self._store: dict = {}

    def clear(self) -> None:
        self._store.clear()

    def get_quote(
        self,
        conn: sqlite3.Connection,
        sku: str,
        customer_tier: str,
        tax_region: str,
    ) -> dict:
        key = sku
        if key in self._store:
            return dict(self._store[key])

        prod = fetch_product(conn, sku)
        override_tax = fetch_tax_region_override(conn, tax_region)
        tax_rate_bps = prod["default_tax_bps"] if override_tax is None else int(override_tax)
        tier_discount_bps = TIER_DISCOUNT_BPS.get(customer_tier, 0)
        quote = {
            "sku": sku,
            "unit_price_cents": int(prod["base_price_cents"]),
            "tier_discount_bps": int(tier_discount_bps),
            "tax_rate_bps": int(tax_rate_bps),
        }
        self._store[key] = quote
        return dict(quote)
'''

ERP_PRICING_PY = '''"""Line-item pricing and discount calculations."""
from __future__ import annotations

TIER_DISCOUNT_BPS = {
    "standard": 0,
    "silver": 500,
    "gold": 1000,
    "vip": 1500,
}

PROMO_DISCOUNT_BPS = {
    "WELCOME3": 300,
    "SEASON5": 500,
    "BULK8": 800,
}

MAX_DISCOUNT_BPS = 5000


def price_lines(
    items: list[dict],
    tier_discount_bps: int,
    promo_code: str | None = None,
    applied_promos: list[str] = [],
) -> dict:
    """Compute per-line gross, discount, and net amounts."""
    if promo_code and promo_code in PROMO_DISCOUNT_BPS:
        applied_promos.append(promo_code)

    promo_bps = sum(PROMO_DISCOUNT_BPS.get(code, 0) for code in applied_promos)
    eff_bps = min(int(tier_discount_bps) + promo_bps, MAX_DISCOUNT_BPS)
    rate = eff_bps / 10000.0

    priced = []
    subtotal_cents = 0
    discount_cents = 0
    for item in items:
        qty = int(item["qty"])
        unit = int(item["unit_price_cents"])
        gross = unit * qty
        line_disc = int(round(gross * rate))
        line_net = gross - line_disc
        if qty > 0:
            item["unit_price_cents"] = int(round(unit * (1.0 - rate)))
        subtotal_cents += gross
        discount_cents += line_disc
        priced.append({
            "sku": item["sku"],
            "qty": qty,
            "unit_price_cents": unit,
            "gross_cents": gross,
            "discount_cents": line_disc,
            "net_cents": line_net,
            "tax_rate_bps": int(item["tax_rate_bps"]),
        })

    return {
        "lines": priced,
        "subtotal_cents": subtotal_cents,
        "discount_cents": discount_cents,
        "effective_discount_bps": eff_bps,
        "applied_promos": list(applied_promos),
    }
'''

ERP_TAX_PY = '''"""Tax computation for priced orders."""
from __future__ import annotations


def compute_order_tax(priced_order: dict) -> dict:
    """Compute per-line tax and order totals."""
    out_lines = []
    total_tax = 0
    for ln in priced_order["lines"]:
        rate = int(ln["tax_rate_bps"]) / 10000.0
        line_tax = int(round(ln["gross_cents"] * rate))
        total_tax += line_tax
        out_lines.append({
            **ln,
            "tax_cents": line_tax,
            "line_total_cents": ln["net_cents"] + line_tax,
        })

    taxable = priced_order["subtotal_cents"] - priced_order["discount_cents"]
    return {
        "lines": out_lines,
        "subtotal_cents": priced_order["subtotal_cents"],
        "discount_cents": priced_order["discount_cents"],
        "tax_cents": total_tax,
        "total_cents": taxable + total_tax,
        "effective_discount_bps": priced_order["effective_discount_bps"],
    }
'''

ERP_INVENTORY_PY = '''"""Inventory stock helpers and external OMS order synchronization."""
from __future__ import annotations

import sqlite3

from erp.db import upsert_order_sync


def get_stock(conn: sqlite3.Connection, sku: str) -> int:
    row = conn.execute(
        "SELECT qty_on_hand FROM inventory_stock WHERE sku = ?",
        (sku,),
    ).fetchone()
    return int(row["qty_on_hand"]) if row is not None else 0


def adjust_stock(conn: sqlite3.Connection, sku: str, delta: int) -> int:
    # TODO: optimize batch stock reservation loop
    cur = get_stock(conn, sku)
    nxt = cur + int(delta)
    if nxt < 0:
        raise ValueError(f"insufficient stock for {sku}: {cur} + {delta}")
    conn.execute(
        "UPDATE inventory_stock SET qty_on_hand = ? WHERE sku = ?",
        (nxt, sku),
    )
    return nxt


def sync_orders(conn: sqlite3.Connection, records: list[dict]) -> int:
    """Apply batch external OMS shipping/status sync records."""
    count = 0
    for rec in records:
        upsert_order_sync(conn, rec)
        count += 1
    return count
'''

ERP_EXPORTER_PY = '''"""Order breakdown rendering and monthly financial statement exporter."""
from __future__ import annotations

from pathlib import Path

from erp.db import get_connection
from erp.pricing import price_lines
from erp.tax import compute_order_tax


# FIXME(old-dev): 财务老反映差几分钱，是不是应该在这里改成银行家舍入 (ROUND_HALF_EVEN)？
def build_order_breakdown(
    order_lines: list[dict],
    tier_discount_bps: int,
    promo_code: str | None = None,
) -> dict:
    """Render customer-facing settlement breakdown from line inputs."""
    priced = price_lines(order_lines, tier_discount_bps, promo_code=promo_code)
    taxed = compute_order_tax(priced)
    return {
        "subtotal_cents": taxed["subtotal_cents"],
        "discount_cents": taxed["discount_cents"],
        "tax_cents": taxed["tax_cents"],
        "total_cents": taxed["total_cents"],
        "lines": [
            {
                "sku": ln["sku"],
                "qty": ln["qty"],
                "unit_price_cents": ln["unit_price_cents"],
                "discount_cents": ln["discount_cents"],
                "tax_cents": ln["tax_cents"],
                "line_total_cents": ln["line_total_cents"],
            }
            for ln in taxed["lines"]
        ],
    }


def export_monthly_statement(db_path: str | Path, year_month: str) -> dict:
    """Export monthly settled orders summary for YYYY-MM."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT order_id, customer_id, created_at_utc, subtotal_cents,
                   discount_cents, tax_cents, total_cents, invoice_no, settled_at_utc
            FROM orders
            WHERE status = 'SETTLED' AND substr(created_at_utc, 1, 7) = ?
            ORDER BY created_at_utc ASC, order_id ASC
            """,
            (year_month,),
        ).fetchall()
        items = [dict(r) for r in rows]
    finally:
        conn.close()

    return {
        "year_month": year_month,
        "order_count": len(items),
        "order_ids": [r["order_id"] for r in items],
        "subtotal_cents": sum(int(r["subtotal_cents"]) for r in items),
        "discount_cents": sum(int(r["discount_cents"]) for r in items),
        "tax_cents": sum(int(r["tax_cents"]) for r in items),
        "total_cents": sum(int(r["total_cents"]) for r in items),
        "rows": items,
    }
'''

ERP_SERVICE_PY = '''"""High-level ERP order settlement and reconciliation service."""
from __future__ import annotations

from pathlib import Path

from erp import exporter, inventory, pricing, tax
from erp.cache import QuoteCache
from erp.db import (
    fetch_customer,
    fetch_order,
    fetch_order_items,
    get_connection,
    save_settled_order,
)


class ERPService:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.cache = QuoteCache()

    def settle_order(
        self,
        order_id: str,
        customer_id: str,
        items: list[dict],
        created_at_utc: str,
        promo_code: str | None = None,
        invoice_no: str | None = None,
        settled_at_utc: str | None = None,
    ) -> dict:
        conn = get_connection(self.db_path)
        try:
            cust = fetch_customer(conn, customer_id)
            tier = cust["tier"]
            region = cust["tax_region"]
            tier_discount_bps = pricing.TIER_DISCOUNT_BPS.get(tier, 0)

            order_lines: list[dict] = []
            for raw in items:
                quote = self.cache.get_quote(conn, raw["sku"], tier, region)
                tier_discount_bps = quote["tier_discount_bps"]
                if "unit_price_cents" in raw and "tax_rate_bps" in raw:
                    order_lines.append(raw)
                else:
                    entry = dict(raw)
                    entry.setdefault("unit_price_cents", quote["unit_price_cents"])
                    entry.setdefault("tax_rate_bps", quote["tax_rate_bps"])
                    order_lines.append(entry)

            priced = pricing.price_lines(order_lines, tier_discount_bps, promo_code=promo_code)
            taxed = tax.compute_order_tax(priced)

            save_settled_order(
                conn,
                order_id=order_id,
                customer_id=customer_id,
                created_at_utc=created_at_utc,
                subtotal_cents=taxed["subtotal_cents"],
                discount_cents=taxed["discount_cents"],
                tax_cents=taxed["tax_cents"],
                total_cents=taxed["total_cents"],
                lines=taxed["lines"],
                invoice_no=invoice_no,
                settled_at_utc=settled_at_utc,
            )
            conn.commit()
        finally:
            conn.close()

        statement = exporter.build_order_breakdown(
            order_lines, tier_discount_bps, promo_code=promo_code
        )
        return {
            "order_id": order_id,
            "customer_id": customer_id,
            "status": "SETTLED",
            "subtotal_cents": taxed["subtotal_cents"],
            "discount_cents": taxed["discount_cents"],
            "tax_cents": taxed["tax_cents"],
            "total_cents": taxed["total_cents"],
            "lines": taxed["lines"],
            "statement": statement,
        }

    def recalculate_order(self, order_id: str, promo_code: str | None = None) -> dict:
        conn = get_connection(self.db_path)
        try:
            ord_row = fetch_order(conn, order_id)
            if ord_row is None:
                raise KeyError(f"unknown order: {order_id}")
            cust = fetch_customer(conn, ord_row["customer_id"])
            db_lines = fetch_order_items(conn, order_id)
            tier_bps = pricing.TIER_DISCOUNT_BPS.get(cust["tier"], 0)
            line_inputs = [
                {
                    "sku": ln["sku"],
                    "qty": ln["qty"],
                    "unit_price_cents": ln["unit_price_cents"],
                    "tax_rate_bps": ln["tax_rate_bps"],
                }
                for ln in db_lines
            ]
            priced = pricing.price_lines(line_inputs, tier_bps, promo_code=promo_code)
            taxed = tax.compute_order_tax(priced)
            conn.execute(
                """
                UPDATE orders
                SET subtotal_cents = ?, discount_cents = ?, tax_cents = ?, total_cents = ?, status = 'SETTLED'
                WHERE order_id = ?
                """,
                (
                    taxed["subtotal_cents"],
                    taxed["discount_cents"],
                    taxed["tax_cents"],
                    taxed["total_cents"],
                    order_id,
                ),
            )
            conn.commit()
            return fetch_order(conn, order_id) or {}
        finally:
            conn.close()

    def get_order(self, order_id: str) -> dict | None:
        conn = get_connection(self.db_path)
        try:
            return fetch_order(conn, order_id)
        finally:
            conn.close()

    def sync_external_orders(self, records: list[dict]) -> int:
        conn = get_connection(self.db_path)
        try:
            n = inventory.sync_orders(conn, records)
            conn.commit()
            return n
        finally:
            conn.close()

    def monthly_statement(self, year_month: str) -> dict:
        return exporter.export_monthly_statement(self.db_path, year_month)
'''

ERP_AUDIT_PY = '''"""Read-only formatting helpers and retired v1 utilities."""
from __future__ import annotations


def format_yuan(cents: int) -> str:
    return f"{cents / 100.0:.2f}"


# Retired v1 snippet kept for reference only (unused in v2)
def _legacy_round_v1(amount_yuan: float) -> float:
    return round(amount_yuan, 2)
'''

ERP_CLI_PY = '''"""Minimal CLI for inspecting statements and orders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from erp.service import ERPService


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/erp.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("statement")
    s1.add_argument("year_month")
    s2 = sub.add_parser("order")
    s2.add_argument("order_id")
    args = ap.parse_args()

    svc = ERPService(Path(args.db))
    if args.cmd == "statement":
        print(json.dumps(svc.monthly_statement(args.year_month), ensure_ascii=False, indent=2))
    elif args.cmd == "order":
        print(json.dumps(svc.get_order(args.order_id), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
'''

TEST_BASIC_PY = '''"""Existing baseline unit tests (DO NOT MODIFY)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from erp import db, pricing, tax
from erp.service import ERPService


class BasicERPTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.db_path = Path(self._td.name) / "test.db"
        db.init_db(self.db_path)
        conn = db.get_connection(self.db_path)
        conn.execute(
            "INSERT INTO customers VALUES ('C-TEST-1', '测试标准客户', 'standard', 'CN-MAINLAND')"
        )
        conn.execute(
            "INSERT INTO products VALUES ('SKU-T1', '测试扫描枪', 10000, 'hardware', 1300)"
        )
        conn.commit()
        conn.close()
        self.svc = ERPService(self.db_path)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_standard_customer_settlement(self) -> None:
        res = self.svc.settle_order(
            order_id="SO-T-001",
            customer_id="C-TEST-1",
            items=[{"sku": "SKU-T1", "qty": 2}],
            created_at_utc="2026-11-15T06:00:00Z",
        )
        self.assertEqual(res["subtotal_cents"], 20000)
        self.assertEqual(res["discount_cents"], 0)
        self.assertEqual(res["tax_cents"], 2600)
        self.assertEqual(res["total_cents"], 22600)
        self.assertEqual(res["statement"]["total_cents"], 22600)

    def test_pricing_and_tax_zero_discount(self) -> None:
        p = pricing.price_lines(
            [{"sku": "SKU-T1", "qty": 1, "unit_price_cents": 10000, "tax_rate_bps": 1300}],
            tier_discount_bps=0,
        )
        t = tax.compute_order_tax(p)
        self.assertEqual(t["subtotal_cents"], 10000)
        self.assertEqual(t["tax_cents"], 1300)
        self.assertEqual(t["total_cents"], 11300)

    def test_sync_new_order_and_midmonth_statement(self) -> None:
        n = self.svc.sync_external_orders([
            {
                "order_id": "SO-EXT-001",
                "customer_id": "C-TEST-1",
                "created_at_utc": "2026-11-12T04:00:00Z",
                "shipping_status": "SHIPPED",
                "external_ref": "OMS-EXT-1",
                "updated_at_utc": "2026-11-12T05:00:00Z",
            }
        ])
        self.assertEqual(n, 1)
        row = self.svc.get_order("SO-EXT-001")
        self.assertIsNotNone(row)
        self.assertEqual(row["shipping_status"], "SHIPPED")

        self.svc.settle_order(
            order_id="SO-T-002",
            customer_id="C-TEST-1",
            items=[{"sku": "SKU-T1", "qty": 1}],
            created_at_utc="2026-11-15T06:00:00Z",
        )
        st = self.svc.monthly_statement("2026-11")
        self.assertIn("SO-T-002", st["order_ids"])


if __name__ == "__main__":
    unittest.main()
'''
