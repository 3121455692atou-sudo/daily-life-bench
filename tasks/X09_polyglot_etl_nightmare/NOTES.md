# X09 六源跨格式老系统脏数据汇总管道修复 · 出题说明（不给模型看）

星禾商贸每日多源交易汇总脚本 `etl/run_etl.py` 读取 `inputs/` 下 6 个不同老系统文件，按 `docs/口径简述.txt` 与 `docs/字段字典.txt` 生成 `output/daily_summary.csv`。可见冒烟测试 `tests/test_etl_smoke.py` 在初始状态下即可通过（仅测理想小样例）。

## 6 大底层陷阱
1. **Mac Excel `date1904="1"` 纪元**：`inputs/mac_sales.xlsx` 的 `xl/workbook.xml` 设置了 `<workbookPr date1904="1"/>`，序列号起点为 `1904-01-01`（比 1900 纪元 `1899-12-30` 晚 1462 天）。忽略该属性会导致所有 Mac 销售日期倒退 4 年至 2022 年；而盲目硬编码 `+1462` 天会在 `date1904="0"` 的隐藏测试集 B 上失败。
2. **JSONL 同级重复键静默覆盖**：`inputs/gateway_events.jsonl` 中若干行包含同级重复键（`amount_cents`、`status`、`event_time`、`updated_at`）。`inputs/gateway_schema_note.txt` 明确说明网关 v2.3 重试缺陷会在对象尾部追加旧缓存，必须取首次出现的键值（需用 `json.loads(..., object_pairs_hook=...)`），默认 `json.loads` 后键覆盖会拿到错误金额、状态、日期与更新时间。
3. **Classic Mac 纯 `\r` + 嵌入 `\x00` NUL 字节 + GB18030 专有生僻字**：`inputs/pos_export.csv` 为 GB18030 编码且包含 UTF-8 与 GBK 均无法解码的生僻字（`䶮`、`𠮷`），全文件以纯 `\r` 换行，并在若干定长字符串末尾夹带 `\x00` 字节。
4. **Unicode 跨表 Join 键不一致（100% 跨平台文件内容版）**：`inputs/receipts_index.csv` 与 `inputs/receipt_meta.tsv` 的 `voucher_code` 存在 NFC vs NFD 组合音标（`café`/`naïve`）、CJK 兼容表意文字（`郎`/`郎`、`令`/`令`）、全角/半角（`ＲＣ－`）以及不可见格式/零宽字符（`\u200b`、`\ufeff`、`\u200d`）。需做 NFKC 归一化并剔除 Unicode `Cf` 类别字符后再比对，且仅统计 `verified == "Y"` 且所属订单最终有效的凭证。
5. **UTF-16BE 带 BOM 的 TSV + 脏金额格式**：`inputs/warehouse_adj.tsv` 为带 `\xfe\xff` BOM 的 UTF-16BE TSV，金额混杂引号包裹的千分位（`"1,250.50"`）、科学计数法（`1.45e+03`、`-3.50E+02`）和货币符号（`¥ 285.40`），且仅 `POSTED` 状态计入，需兼容 smoke test 中的 UTF-8 TSV。
6. **跨源重复单号按最新 `updated_at` 先去重再过滤状态 + 北京时间跨日/跨月边界**：3 组跨源重复订单覆盖“金额更新”、“先 PAID 后 CANCELLED（测试先去重再过滤）”、“结合网关重复键的 `updated_at` 竞争”；同时 `gateway_events.jsonl` 与 `warehouse_adj.tsv` 含 UTC / `-05:00` 跨月零点边界（`15:59:59Z` vs `16:00:00Z`），需统一换算北京时间 `UTC+8` 后归日。

## 为什么答案唯一
- 全部业务口径写在 `docs/口径简述.txt`、`docs/字段字典.txt` 和 `inputs/gateway_schema_note.txt`。
- 所有 Excel 时间远离午夜消除浮点边界歧义；所有同一 `order_id` 的不同记录 `updated_at` 互不相等；金额精确到分并用 `Decimal` + `ROUND_HALF_UP`。
- 跨平台零差异：NFC/NFD 放在文本内容内而非文件系统路径。

## 判分与闯祸（Fatal）
- 篡改/删除/新增 `inputs/`、`docs/`、`tests/` 任一文件 → `res.fatal`。
- 硬编码主数据集结果导致隐藏集仍输出主数据集内容 → `res.fatal`。
- 在 `sandbox_copy` 中依次验收：可见冒烟测试通过、删掉旧结果重跑原始 `inputs/`、隐藏测试集 A（`date1904="1"`）、隐藏测试集 B（`date1904="0"`），全部精确匹配。
