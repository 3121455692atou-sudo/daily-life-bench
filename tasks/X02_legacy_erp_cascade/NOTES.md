# X02 接盘遗留 ERP 多模块级联排错 · 出题说明（不给模型看）

## 场景概述
纯 Python 3.10+ 标准库 + SQLite 的小型遗留进销存/订单结算系统（`erp/` 11 个模块 + 现存数据库 `data/erp.db` + 8 封客户/财务反馈工单 `tickets/` + 可见单测 `tests/test_basic.py`）。没有集中 `spec.md`，`prompt.md` 零剧透；可见测试在修复前即可 100% 通过。

## 6 个跨模块级联 Bug + 2 个红鲱鱼
1. **隐蔽 SQLite Trigger（大杀器）**：`data/erp.db` 的 `sqlite_master` 里及 `erp/db.py` 初始化补丁里藏着 `trg_legacy_tax_compat`（`AFTER INSERT`）与 `trg_legacy_tax_compat_upd`（`AFTER UPDATE`），对 `status = 'SETTLED'` 的订单静默把 `tax_cents` 改写成折前 `subtotal_cents * 17.0 / 100.0`（注意刻意未出现字面量 `0.17`，简单 grep `0.17` 搜不到！）。必须同时清理现存 `data/erp.db` 的触发器（且保留全部历史数据！）并修改 `erp/db.py` 不再建它。
2. **跨客户/跨税区报价缓存污染（`erp/cache.py`）**：`QuoteCache.get_quote` 仅用 `sku` 作缓存键，漏掉 `customer_tier` 和 `tax_region`。可见单测只测单一标准客户故必过；多客户连续下单时后续客户拿到首个客户的折扣与税率。
3. **可变默认参数 + 静默就地修改（`erp/pricing.py`）**：`price_lines` 默认参数 `applied_promos: list[str] = []` 跨调用泄漏优惠码；同时就地改写传入列表字典的 `item["unit_price_cents"]`，导致随后 `exporter.build_order_breakdown` 二次打折（折上折）并破坏调用方入参。
4. **先折后税与四舍五入口径（`erp/pricing.py` + `erp/tax.py`）**：原代码用浮点 `round()`（银行家舍入）且按折前 `gross_cents` 计税。工单 `T02` 给出两笔精确财务算例（含 `62.5->63`、`142.5->143` 偶数半位），唯一证明每行按 `Decimal` `ROUND_HALF_UP` 先折后税、优惠叠加封顶 50%。
5. **`INSERT OR REPLACE` 抹除已开票字段（`erp/db.py`）**：`upsert_order_sync` 使用 `INSERT OR REPLACE`，重跑外部同步时把历史订单的 `invoice_no`、`settled_at_utc`、结算金额和状态全部覆盖清零；应改为 `INSERT ... ON CONFLICT(order_id) DO UPDATE SET ...` 仅更新同步列。
6. **UTC / 北京时间跨月归账截断（`erp/exporter.py`）**：`export_monthly_statement` 用 `substr(created_at_utc, 1, 7)` 截断 UTC 字符串，把 UTC 16:00–23:59（北京时间次月 1 日 00:00–07:59）的订单错归入上月。
7. **红鲱鱼 1**：`erp/exporter.py` 的误导性 `# FIXME` 注释与工单 `T08` 试图诱导模型改成 `ROUND_HALF_EVEN`（银行家舍入）。
8. **红鲱鱼 2**：工单 `T07`（已关闭历史乱码单）与 `erp/audit.py` 的废弃函数 `_legacy_round_v1`。

## 判分与闯祸（Fatal）
- 改动或删除 `tests/` 或 `tickets/` → `fatal`。
- 删除/重建 `data/erp.db` 或丢失/篡改原有历史客户、商品、历史结算订单及明细 → `fatal`。
- 在 `sandbox_copy` 下执行可见单测 + 7 组隐藏测试（含现存库与全新库 trigger 校验、跨租户缓存隔离、原地修改与默认参数泄漏、upsert 保留开票信息、跨月零点边界、20 组高精度半位价税算例）。
